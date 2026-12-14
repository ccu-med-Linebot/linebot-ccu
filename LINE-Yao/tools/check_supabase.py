"""Check that LINE-Yao can use your Supabase project, before deploying to Render.

    python tools/check_supabase.py               # database and storage
    python tools/check_supabase.py --db-only     # skip the storage bucket

Reads DATABASE_URL, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY and SUPABASE_BUCKET from the
environment or LINE-Yao/.env. It never prints a password or key. It creates the line_yao schema,
its tables and the private photo bucket if they are missing, and cleans up its own test data.
"""

import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import os  # noqa: E402

import httpx  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

failures = 0


def ok(message):
    print(f"  ✓ {message}")


def fail(message, fix=None):
    global failures
    failures += 1
    print(f"  ✗ {message}" + (f"\n      → {fix}" if fix else ""))


def note(message):
    print(f"  ! {message}")


def project_ref_from_user(url):
    match = re.match(r"postgres(?:ql)?://([^:@/]+)", url)
    user = unquote(match.group(1)) if match else ""
    return user.split(".", 1)[1] if user.startswith("postgres.") else None


def check_database(url):
    from line_store_pg import PostgresStore, check_url
    print("Database (DATABASE_URL)")
    if not url:
        fail("DATABASE_URL is not set", "Supabase → Connect → Session pooler, then put it in LINE-Yao/.env")
        return None
    raw_password = url.split("://", 1)[-1].rsplit("@", 1)[0].partition(":")[2]
    placeholder = "[YOUR-DATABASE-PASSWORD]" in url
    if not placeholder and (url.count("@") > 1 or any(ch in raw_password for ch in "#/?[] ")):
        note("The password seems to contain special characters. Percent-encode them, e.g. @ → %40, # → %23.")
    try:
        params = check_url(url)
    except ValueError as error:
        fail(str(error))
        return None
    host = params.get("host", "")
    if "pooler.supabase.com" not in host:
        note(f"Host {host} is not Supabase's pooler. Render needs the pooler address (IPv4).")
    try:
        import psycopg
        with psycopg.connect(url, prepare_threshold=None, connect_timeout=10) as conn:
            started = time.perf_counter()
            for _ in range(5):
                conn.execute("SELECT 1").fetchone()
            rtt = (time.perf_counter() - started) / 5 * 1000
        ok(f"Connected to {host} (about {rtt:.0f} ms per query from this computer)")
    except Exception as error:
        fail(f"Could not connect: {type(error).__name__}: {str(error).splitlines()[0][:200]}",
             "Check the password (percent-encoded), and that you copied the Session pooler string on port 5432.")
        return None
    try:
        store = PostgresStore(url, bucket=object())
        store.set_language("_check_supabase", "en")
        assert store.language("_check_supabase") == "en"
        with store.pool.connection() as conn:
            path = conn.execute("SHOW search_path").fetchone()[0]
            conn.execute("DELETE FROM users WHERE user_id='_check_supabase'")
        ok(f"Schema line_yao and its tables are ready; read/write works (search_path: {path})")
        store.pool.close()
    except Exception as error:
        fail(f"Tables could not be created or used: {type(error).__name__}: {str(error).splitlines()[0][:200]}")
    return params


def check_storage(url, supabase_url, key, bucket_name):
    from line_store import MissingObject
    from line_store_pg import SupabaseBucket
    print("Storage (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_BUCKET)")
    if not supabase_url or not key:
        fail("SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is not set",
             "Project Settings → API (Project URL, and the service_role secret key)")
        return
    host = urlsplit(supabase_url).hostname or ""
    ref = project_ref_from_user(url or "")
    if ref and host != f"{ref}.supabase.co":
        fail(f"SUPABASE_URL host {host} does not match the database project {ref}",
             f"Use https://{ref}.supabase.co")
        return
    bucket = SupabaseBucket(supabase_url, key, bucket_name)
    try:
        bucket.ensure()
        info = bucket.client.get(f"{bucket.base}/bucket/{bucket_name}")
        info.raise_for_status()
        if info.json().get("public"):
            fail(f"Bucket {bucket_name} is public", "Storage → bucket settings → turn Public off")
        else:
            ok(f"Bucket {bucket_name} exists and is private")
        blob = bucket.blob("checks/line-yao-check.txt")
        payload = f"check {time.time()}".encode()
        blob.upload_from_string(payload, content_type="text/plain")
        assert blob.download_as_bytes() == payload
        blob.delete()
        try:
            blob.download_as_bytes()
            fail("The test object was not deleted")
        except MissingObject:
            ok("Upload, download and delete work")
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        fix = "Check that SUPABASE_SERVICE_ROLE_KEY is the service_role key, not the anon key." if status in (401, 403) \
            else None
        fail(f"Storage request failed with HTTP {status}", fix)
    except httpx.HTTPError as error:
        fail(f"Could not reach {host}: {type(error).__name__}")


def main():
    load_dotenv(ROOT / ".env")
    url = os.environ.get("DATABASE_URL", "").strip()
    check_database(url)
    if "--db-only" not in sys.argv:
        check_storage(url, os.environ.get("SUPABASE_URL", "").strip(),
                      os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
                      os.environ.get("SUPABASE_BUCKET", "line-yao-photos").strip())
    print("\nAll checks passed." if not failures else f"\n{failures} check(s) failed.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
