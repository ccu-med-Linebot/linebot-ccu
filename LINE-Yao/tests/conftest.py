import os
import sys
from datetime import datetime
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contract.schema import Schedule  # noqa: E402
from line_bot import TAIPEI, Bot  # noqa: E402
from line_store import SqliteStore  # noqa: E402

PATIENT, CAREGIVER, OTHER = ("U" + c * 32 for c in "123")


def fixture_schedule(drugs=None):
    schedule = Schedule.model_validate_json((ROOT / "contract/fixtures/schedule_example.json").read_bytes())
    if drugs is not None:
        schedule.drugs = schedule.drugs[:drugs]
    return schedule


def png(color="white", size=(16, 16), mode="RGB"):
    data = BytesIO()
    Image.new(mode, size, color).save(data, "PNG")
    return data.getvalue()


class Clock:
    """A settable Taipei clock for Bot(now=...)."""

    def __init__(self, when=None):
        self.when = when or datetime(2026, 12, 14, 7, 0, tzinfo=TAIPEI)

    def __call__(self):
        return self.when


class MemoryBucket:
    """Stands in for a Cloud Storage bucket when tests run FirestoreStore against the emulator."""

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


def firestore_store():
    import uuid

    from line_store_gcp import FirestoreStore
    return FirestoreStore(project="demo-line-yao", prefix=f"t{uuid.uuid4().hex[:8]}_", bucket=MemoryBucket())


def use_firestore():
    """TEST_STORE=firestore plus FIRESTORE_EMULATOR_HOST runs every bot test against Firestore."""
    return os.environ.get("TEST_STORE") == "firestore" and bool(os.environ.get("FIRESTORE_EMULATOR_HOST"))


@pytest.fixture
def store(tmp_path):
    return firestore_store() if use_firestore() else SqliteStore(tmp_path)


def make_family(store, schedule=None, *, patient=PATIENT, caregiver=CAREGIVER):
    family = store.register(caregiver)
    if patient:
        assert store.join(patient, store.invite(caregiver)) == family
    if schedule is not None:
        store.update(family, {"active": schedule.model_dump_json()})
    return family


def make_bot(store, family, *, times=None, delay=30, now=None, public_url="https://bot.example"):
    return Bot(store, family, "secret", "token", default_times=times or {}, test_only=not times,
               delay=delay, public_url=public_url, now=now or (lambda: datetime.now(TAIPEI)))
