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
