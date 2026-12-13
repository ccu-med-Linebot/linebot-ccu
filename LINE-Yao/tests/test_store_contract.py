"""The same behaviour from every Store backend.

SQLite always runs. Firestore runs when FIRESTORE_EMULATOR_HOST points at the Firestore emulator
(CI starts one); its photos and cache go to an in-memory bucket stand-in.
"""

import os
import uuid

import pytest

import line_store
from line_store import SqliteStore


class MemoryBucket:
    def __init__(self):
        self.blobs = {}

    def blob(self, name):
        bucket = self

        class Blob:
            def upload_from_string(self, data, content_type=None):
                bucket.blobs[name] = bytes(data)

            def download_as_bytes(self):
                if name not in bucket.blobs:
                    from google.api_core.exceptions import NotFound
                    raise NotFound(name)
                return bucket.blobs[name]

            def delete(self):
                bucket.blobs.pop(name, None)

        return Blob()

    def list_blobs(self, prefix=""):
        return [type("B", (), {"name": n})() for n in list(self.blobs) if n.startswith(prefix)]


def backends():
    yield "sqlite"
    if os.environ.get("FIRESTORE_EMULATOR_HOST"):
        yield "firestore"


@pytest.fixture(params=list(backends()))
def store(request, tmp_path):
    if request.param == "sqlite":
        return SqliteStore(tmp_path)
    from line_store_gcp import FirestoreStore
    return FirestoreStore(project="demo-line-yao", prefix=f"t{uuid.uuid4().hex[:8]}_", bucket=MemoryBucket())


def advance(monkeypatch, seconds):
    import time as real_time
    later = real_time.time() + seconds
    monkeypatch.setattr(line_store.time, "time", lambda: later)
    try:
        import line_store_gcp
        monkeypatch.setattr(line_store_gcp.time, "time", lambda: later)
    except ImportError:
        pass


def test_invites_expire_and_are_single_use(store, monkeypatch):
    first = store.register("caregiver")
    second = store.register("other")
    assert store.register("caregiver") == first
    old = store.invite("caregiver")
    code = store.invite("caregiver")
    assert not store.join("patient", old)  # a new code replaces the old one
    assert not store.join("other", code)  # already a member elsewhere
    assert store.join("patient", code.lower()) == first
    assert not store.join("third", code)
    assert not store.invite("caregiver")  # the family is full
    assert store.members(first) == {"patient": "patient", "caregiver": "caregiver"}
    assert store.membership("patient") == (first, "patient")
    code = store.invite("other")
    advance(monkeypatch, 901)
    assert not store.join("third", code)
    assert store.members(second) == {"caregiver": "other"}
    assert sorted(store.families()) == sorted([first, second])


def test_leaving(store, monkeypatch):
    family = store.register("caregiver")
    store.join("patient", store.invite("caregiver"))
    assert not store.leave("patient", "wrong", family, "patient")
    nonce = store.request_leave("patient")
    assert not store.leave("patient", nonce, family, "caregiver")
    assert store.leave("patient", nonce, family, "patient")
    assert store.membership("patient") is None and store.members(family) == {"caregiver": "caregiver"}
    assert not store.leave("patient", nonce, family, "patient")  # nonce used up

    store.join("patient", store.invite("caregiver"))
    nonce = store.request_leave("caregiver")
    advance(monkeypatch, 301)
    assert not store.leave("caregiver", nonce, family, "caregiver")  # expired
    monkeypatch.undo()
    nonce = store.request_leave("caregiver")
    assert store.leave("caregiver", nonce, family, "caregiver")
    assert store.members(family) == {} and store.membership("patient") is None
    assert store.families() == []
    assert store.register("caregiver") == family  # the caregiver keeps their home family


def test_state_language_and_receipts(store):
    family = store.register("caregiver")
    assert store.get(family, "draft") is None
    store.update(family, {"draft": "{}", "mode": "label"})
    store.update(family, {"mode": "pill:x:y"}, delete=("draft",))
    assert store.get(family, "draft") is None and store.get(family, "mode") == "pill:x:y"
    assert store.language("caregiver") is None
    store.set_language("caregiver", "en")
    store.set_language("someone-new", "zh")
    assert store.language("caregiver") == "en" and store.language("someone-new") == "zh"
    assert store.membership("someone-new") is None
    assert not store.receipt_seen(family, "1")
    store.add_receipt(family, "1")
    assert store.receipt_seen(family, "1")


def test_photos(store):
    family = store.register("caregiver")
    store.put_photo(family, "s1", "d1", b"one")
    store.put_photo(family, "s1", "d2", b"two", source="tfda")
    store.put_photo(family, "s2", "d1", b"old")
    assert store.get_photo(family, "s1", "d1") == b"one"
    assert store.photos(family, "s1")["d2"]["source"] == "tfda"
    assert len(store.photos(family, "s1")["d1"]["sha256"]) == 64
    store.copy_photos(family, "s1", "s3")
    assert store.get_photo(family, "s3", "d2") == b"two" and store.photos(family, "s3")["d2"]["source"] == "tfda"
    store.delete_photos(family, "s3", ["d1"])
    assert set(store.photos(family, "s3")) == {"d2"}
    store.keep_photos(family, {"s1"})
    assert store.photos(family, "s2") == {} and store.photos(family, "s3") == {}
    assert set(store.photos(family, "s1")) == {"d1", "d2"}
    store.delete_photos(family, "s1")
    assert store.photos(family, "s1") == {} and store.get_photo(family, "s1", "d1") is None
    store.cache_put("tfda/permit", b"jpeg")
    assert store.cache_get("tfda/permit") == b"jpeg" and store.cache_get("missing") is None


def test_doses(store):
    family = store.register("caregiver")
    assert store.add_dose(family, "a", "morning", "2026-12-14T08:00:00+08:00")
    assert not store.add_dose(family, "a", "noon", "2026-12-14T12:00:00+08:00")
    store.add_dose(family, "b", "noon", "2026-12-14T12:00:00+08:00")
    assert [d["id"] for d in store.doses(family)] == ["a", "b"]
    assert store.dose(family, "a")["slot"] == "morning" and store.dose(family, "zzz") is None
    assert not store.update_dose(family, "a", {"confirmed": True}, require={"reminded": True})
    assert store.update_dose(family, "a", {"reminded": True})
    assert store.update_dose(family, "a", {"confirmed": True, "confirmed_at": "x"}, require={"reminded": True})
    assert [d["id"] for d in store.doses(family, confirmed=True)] == ["a"]
    store.cancel_open_doses(family)
    assert store.dose(family, "b")["cancelled"] and not store.dose(family, "a")["cancelled"]
    store.revive_dose(family, "b", "noon", "2026-12-14T12:30:00+08:00")
    assert not store.dose(family, "b")["cancelled"] and store.dose(family, "b")["due"].endswith("12:30:00+08:00")
    store.update_dose(family, "b", {"reminded": True, "cancelled": True})
    store.revive_dose(family, "b", "noon", "2026-12-14T13:00:00+08:00")
    assert store.dose(family, "b")["cancelled"]  # a reminder that was already sent stays cancelled
    store.revive_dose(family, "c", "evening", "2026-12-14T18:00:00+08:00")
    assert store.dose(family, "c")["slot"] == "evening"
