import json

import httpx
import pytest

pytest.importorskip("psycopg_pool")
from line_store import MissingObject  # noqa: E402
from line_store_pg import SupabaseBucket  # noqa: E402


def test_supabase_storage_calls():
    seen, objects = [], {}

    def handler(request):
        seen.append(request)
        path = request.url.path.removeprefix("/storage/v1/object/photos/")
        if request.url.path == "/storage/v1/bucket":
            return httpx.Response(400, json={"error": "Duplicate"})  # already exists is fine
        if request.method == "POST":
            objects[path] = request.content
            return httpx.Response(200, json={"Key": path})
        if request.method == "GET":
            return httpx.Response(200, content=objects[path]) if path in objects else \
                httpx.Response(400, json={"statusCode": "404", "error": "not_found"})
        if request.method == "DELETE":
            for prefix in json.loads(request.content)["prefixes"]:
                objects.pop(prefix, None)
            return httpx.Response(200, json=[])
        return httpx.Response(500)

    bucket = SupabaseBucket("https://abc.supabase.co/", "service-key", "photos", transport=httpx.MockTransport(handler))
    bucket.ensure()
    bucket.blob("families/f/s/d1.jpg").upload_from_string(b"jpeg")
    assert bucket.blob("families/f/s/d1.jpg").download_as_bytes() == b"jpeg"
    bucket.blob("families/f/s/d1.jpg").delete()
    with pytest.raises(MissingObject):
        bucket.blob("families/f/s/d1.jpg").download_as_bytes()
    upload = next(r for r in seen if r.method == "POST" and "/object/" in r.url.path)
    assert upload.headers["authorization"] == "Bearer service-key" and upload.headers["apikey"] == "service-key"
    assert upload.headers["x-upsert"] == "true"


def test_database_url_checks():
    from line_store_pg import check_url
    pooler = "aws-0-ap-northeast-1.pooler.supabase.com"
    with pytest.raises(ValueError, match="no database password"):
        check_url(f"postgresql://postgres.ref:[YOUR-DATABASE-PASSWORD]@{pooler}:5432/postgres")
    with pytest.raises(ValueError, match="no database password"):
        check_url(f"postgresql://postgres.ref@{pooler}:5432/postgres")
    with pytest.raises(ValueError, match="Session pooler"):
        check_url(f"postgresql://postgres.ref:secret@{pooler}:6543/postgres")
    assert check_url(f"postgresql://postgres.ref:p%40ss@{pooler}:5432/postgres")["password"] == "p@ss"


def test_schema_is_set_per_connection_without_startup_options():
    import os
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("needs TEST_DATABASE_URL")
    from conftest import postgres_store
    store = postgres_store()
    with store.pool.connection() as conn:
        assert conn.execute("SHOW search_path").fetchone()[0].startswith("t_")
        assert "options" not in conn.info.dsn
    store.set_language("someone", "en")
    assert store.language("someone") == "en"
