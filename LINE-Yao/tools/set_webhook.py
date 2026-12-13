"""Point the LINE channel's webhook at a deployed bot, after LINE confirms it can reach it.

    python tools/set_webhook.py https://line-yao-xxxxx.a.run.app

Reads LINE_CHANNEL_ACCESS_TOKEN from the environment or from LINE-Yao/.env.
Run it once after the first deploy, or whenever the service URL changes.
"""

import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

LINE_WEBHOOK = "https://api.line.me/v2/bot/channel/webhook"


def call(client, token, method, path, **kwargs):
    return client.request(method, LINE_WEBHOOK + path, headers={"Authorization": f"Bearer {token}"}, **kwargs)


def main(base_url: str) -> None:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set LINE_CHANNEL_ACCESS_TOKEN first.")
    parts = urlsplit(base_url)
    if parts.scheme != "https" or not parts.hostname:
        raise SystemExit("Give the service's https:// URL.")
    endpoint = f"https://{parts.netloc}/line/webhook"
    with httpx.Client(timeout=15) as client:
        if client.get(f"https://{parts.netloc}/healthz").status_code != 200:
            raise SystemExit("The service did not answer /healthz. Check that the deploy finished.")
        failure = "LINE could not verify the webhook."
        for _ in range(5):
            probe = call(client, token, "POST", "/test", json={"endpoint": endpoint})
            if probe.is_success and probe.json().get("success") is True:
                break
            status = probe.json().get("statusCode") if probe.is_success else None
            if status == 401:
                raise SystemExit("LINE reached the bot but the signature was rejected. "
                                 "Check that the deployed LINE_CHANNEL_SECRET belongs to this channel.")
            failure = f"LINE webhook test failed (HTTP {status or probe.status_code})."
            time.sleep(3)
        else:
            raise SystemExit(failure)
        saved = call(client, token, "PUT", "/endpoint", json={"endpoint": endpoint})
        if not saved.is_success:
            raise SystemExit(f"LINE rejected saving the webhook (HTTP {saved.status_code}).")
        current = call(client, token, "GET", "/endpoint").json()
    print(f"Webhook set to {current.get('endpoint')}.")
    if not current.get("active"):
        print("Turn on 'Use webhook' once in the LINE Developers Console (Messaging API tab).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
