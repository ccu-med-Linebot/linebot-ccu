"""Start the local LINE bot and publish its webhook through a temporary tunnel."""

import base64
import hashlib
import hmac
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
STATE = ROOT / ".localdb"
EDITION = "pairing-v2"
STOP_REQUEST = STATE / "line-stop.request"
QUICK_TUNNEL_RETRY_AT = STATE / "quick-tunnel-retry-at"
LOCAL_ORIGIN = "http://127.0.0.1:8001"
WEBHOOK_PATH = "/line/webhook"
LINE_WEBHOOK = "https://api.line.me/v2/bot/channel/webhook"
TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
DOWNLOAD_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"


def line_call(client, token, method, path, **kwargs):
    return client.request(method, LINE_WEBHOOK + path,
                          headers={"Authorization": f"Bearer {token}"}, **kwargs)


def verify(client, token, endpoint=None):
    request = {"json": {"endpoint": endpoint}} if endpoint else {}
    result = line_call(client, token, "POST", "/test", **request)
    return result.is_success and result.json().get("success") is True


class TunnelRateLimit(RuntimeError):
    pass


def check_stop():
    if STOP_REQUEST.exists():
        raise InterruptedError("Stopped by user.")


def wait_for_quick_tunnel():
    try:
        retry_at = int(QUICK_TUNNEL_RETRY_AT.read_text(encoding="ascii"))
    except (FileNotFoundError, ValueError):
        return
    seconds = retry_at - int(time.time())
    if seconds > 0:
        print(f"Cloudflare limited new tunnels. Next attempt in {seconds} seconds. Keep START open.", flush=True)
    while time.time() < retry_at:
        check_stop()
        time.sleep(1)


def connect_tunnel(client, token, processes):
    endpoint = os.environ.get("LINE_PUBLIC_WEBHOOK_URL", "").strip()
    if endpoint:
        parsed = urlsplit(endpoint)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path != WEBHOOK_PATH or parsed.query or parsed.fragment):
            raise ValueError("LINE_PUBLIC_WEBHOOK_URL must be an HTTPS URL ending in /line/webhook.")
        return save_webhook(client, token, endpoint)
    delays = iter((60, 120, 240))
    while True:
        check_stop()
        wait_for_quick_tunnel()
        try:
            active = public_tunnel(client, token, processes)
            QUICK_TUNNEL_RETRY_AT.unlink(missing_ok=True)
            return active
        except TunnelRateLimit:
            seconds = next(delays, None)
            QUICK_TUNNEL_RETRY_AT.write_text(str(int(time.time()) + (seconds or 240)), encoding="ascii")
            if seconds is None:
                raise
            print("Cloudflare rejected the new Quick Tunnel (HTTP 429). The bot is running locally.", flush=True)


def public_tunnel(client, token, processes):
    status = line_call(client, token, "GET", "/endpoint")
    if status.status_code != 404 and not status.is_success:
        raise RuntimeError(f"Could not read the LINE webhook (HTTP {status.status_code}).")
    saved = status.json() if status.is_success else {}
    old = saved.get("endpoint", "")
    parsed = urlsplit(old)
    if old and not (parsed.scheme == "https" and TUNNEL_URL.fullmatch(
        f"https://{parsed.netloc}"
    ) and parsed.path == WEBHOOK_PATH and not parsed.query and not parsed.fragment):
        raise RuntimeError("LINE already has another webhook URL. The launcher left it in place.")
    if old and verify(client, token):
        return saved.get("active", False)

    executable = STATE / "cloudflared.exe"
    if not executable.is_file():
        found = shutil.which("cloudflared")
        if found:
            shutil.copy2(found, executable)
        else:
            if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}:
                raise RuntimeError("Install cloudflared and put it on PATH before running this launcher.")
            print("Downloading Cloudflare Quick Tunnel for first use...", flush=True)
            temporary = executable.with_suffix(".download")
            try:
                with urlopen(DOWNLOAD_URL, timeout=45) as response, temporary.open("wb") as output:
                    shutil.copyfileobj(response, output)
                temporary.replace(executable)
            except OSError as error:
                temporary.unlink(missing_ok=True)
                raise RuntimeError("Could not download cloudflared.") from error

    log_path = STATE / "line-launch-tunnel.log"
    with log_path.open("wb") as log:
        tunnel = subprocess.Popen(
            [str(executable), "tunnel", "--url", LOCAL_ORIGIN, "--protocol", "http2", "--no-autoupdate"],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
        )
    processes.append(tunnel)
    for _ in range(25):
        check_stop()
        log = log_path.read_text(encoding="utf-8", errors="replace")
        match = TUNNEL_URL.search(log)
        if match and "Registered tunnel connection" in log:
            endpoint = match[0] + WEBHOOK_PATH
            break
        if tunnel.poll() is not None:
            if "status 429" in log:
                processes.remove(tunnel)
                raise TunnelRateLimit("Cloudflare is limiting new Quick Tunnels (HTTP 429).")
            raise RuntimeError("Quick Tunnel stopped. Check .localdb/line-launch-tunnel.log.")
        time.sleep(1)
    else:
        raise RuntimeError("Quick Tunnel did not connect. Check .localdb/line-launch-tunnel.log.")

    return save_webhook(client, token, endpoint)


def save_webhook(client, token, endpoint):
    failure = "LINE webhook verification did not succeed."
    for _ in range(10):
        check_stop()
        probe = line_call(client, token, "POST", "/test", json={"endpoint": endpoint})
        if probe.is_success:
            details = probe.json()
            if details.get("success") is True:
                result = line_call(client, token, "PUT", "/endpoint", json={"endpoint": endpoint})
                if result.is_success:
                    break
                failure = f"LINE rejected saving the webhook (HTTP {result.status_code})."
            else:
                webhook_status = details.get("statusCode")
                if webhook_status == 401:
                    raise RuntimeError("LINE reached the bot but its signature was rejected. Check that both LINE credentials are from the same channel.")
                if isinstance(webhook_status, int):
                    failure = f"LINE reached the webhook but received HTTP {webhook_status}."
        else:
            failure = f"LINE webhook test returned HTTP {probe.status_code}."
        time.sleep(3)
    else:
        raise RuntimeError(failure)

    current = line_call(client, token, "GET", "/endpoint")
    if not current.is_success or current.json().get("endpoint") != endpoint or not verify(client, token):
        raise RuntimeError("LINE could not verify the saved webhook.")
    return current.json().get("active", False)


def local_bot(client, secret, processes):
    body = b'{"events":[]}'
    signature = base64.b64encode(hmac.digest(secret.encode(), body, hashlib.sha256)).decode()

    def probe():
        try:
            response = client.post(LOCAL_ORIGIN + WEBHOOK_PATH, content=body,
                                   headers={"x-line-signature": signature}, timeout=2)
            if response.status_code == 200 and response.headers.get("X-Line-Bot-Edition") != EDITION:
                raise RuntimeError("Another LINE Bot version is running. Stop it with its STOP button first.")
            return response.status_code
        except httpx.TransportError:
            return None

    status = probe()
    if status == 200:
        return
    if status is not None:
        raise RuntimeError("Port 8001 is already serving a different app or different LINE credentials.")
    with (STATE / "line-launch-bot.log").open("wb") as log:
        bot = subprocess.Popen(
            [sys.executable, "-B", "-m", "uvicorn", "line_bot:app", "--host", "127.0.0.1",
             "--port", "8001", "--no-access-log", "--app-dir", str(ROOT)],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
        )
    processes.append(bot)
    for _ in range(20):
        check_stop()
        if probe() == 200:
            return
        if bot.poll() is not None:
            break
        time.sleep(0.5)
    raise RuntimeError("The bot did not start. Check .localdb/line-launch-bot.log.")


def main():
    os.chdir(ROOT)
    load_dotenv(ROOT / ".env")
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
    secret = os.environ.get("LINE_CHANNEL_SECRET", "").strip()
    if not token or not secret:
        raise RuntimeError("Set LINE_CHANNEL_SECRET and LINE_CHANNEL_ACCESS_TOKEN in .env first.")
    STATE.mkdir(exist_ok=True)
    STOP_REQUEST.unlink(missing_ok=True)
    processes = []
    try:
        with httpx.Client(timeout=10, trust_env=False) as client:
            print("Checking LINE Bot and HTTPS tunnel...", flush=True)
            local_bot(client, secret, processes)
            active = connect_tunnel(client, token, processes)
            if active:
                print("LINE Webhook verified. Add the bot or send /menu. Open Pairing & role to invite a patient.", flush=True)
            else:
                print("Webhook URL verified. Turn on Use webhook in the LINE Developers Console.", flush=True)
        if processes:
            print("Keep this window open. Double-click STOP-LINE-BOT.cmd to stop.", flush=True)
        else:
            print("The bot and tunnel were already running.", flush=True)
        while processes and not STOP_REQUEST.exists() and all(process.poll() is None for process in processes):
            time.sleep(2)
        if STOP_REQUEST.exists():
            print("Stopped.", flush=True)
        elif processes:
            raise RuntimeError("A service stopped. Reopen the launcher, or check the logs in .localdb.")
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, InterruptedError):
        print("\nStopped.")
    except (RuntimeError, OSError, httpx.HTTPError, ValueError) as error:
        print(f"Unable to start LINE Bot: {error}", file=sys.stderr)
        sys.exit(1)
