"""Where F1 keeps schedules: every version is kept, nothing is overwritten.

STORE=firestore uses collection `schedules` (doc id `{schedule_id}_v{version}`);
otherwise a JSON-file store under LOCAL_DB (default .localdb/) with the same layout F2 reads.
"""

import os
import shutil
from pathlib import Path
from typing import Protocol

from contract.schema import Schedule

ROOT = Path(__file__).resolve().parent.parent


class ScheduleRepo(Protocol):
    def save(self, schedule: Schedule) -> None: ...
    def latest(self, schedule_id: str) -> Schedule | None: ...
    def for_patient(self, patient_id: str) -> list[Schedule]: ...  # latest version of each, newest first
    def delete(self, schedule_id: str) -> bool: ...  # every version; False if there was none


class JsonScheduleRepo:
    def __init__(self, root: Path):
        self.dir = root / "schedules"

    def save(self, schedule: Schedule) -> None:
        path = self.dir / schedule.schedule_id / f"v{schedule.version}.json"
        if path.exists():
            raise FileExistsError(f"{schedule.schedule_id} v{schedule.version} already saved")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(schedule.model_dump_json(indent=2), encoding="utf-8")

    def latest(self, schedule_id: str) -> Schedule | None:
        versions = sorted((self.dir / schedule_id).glob("v*.json"), key=lambda p: int(p.stem[1:]))
        return Schedule.model_validate_json(versions[-1].read_text(encoding="utf-8")) if versions else None

    def for_patient(self, patient_id: str) -> list[Schedule]:
        found = [s for d in self.dir.glob("*") if (s := self.latest(d.name)) and s.patient_id == patient_id]
        return sorted(found, key=lambda s: s.created_at, reverse=True)

    def delete(self, schedule_id: str) -> bool:
        folder = self.dir / schedule_id
        if "/" in schedule_id or schedule_id in ("", ".", "..") or not folder.is_dir():
            return False
        shutil.rmtree(folder)
        return True


class FirestoreScheduleRepo:
    def __init__(self):
        import firebase_admin
        from firebase_admin import firestore

        if not firebase_admin._apps:
            firebase_admin.initialize_app()  # GOOGLE_APPLICATION_CREDENTIALS
        self.col = firestore.client().collection("schedules")

    def save(self, schedule: Schedule) -> None:
        self.col.document(f"{schedule.schedule_id}_v{schedule.version}").create(schedule.model_dump(mode="json"))

    def latest(self, schedule_id: str) -> Schedule | None:
        docs = self.col.where("schedule_id", "==", schedule_id).order_by("version", direction="DESCENDING").limit(1).get()
        return Schedule.model_validate(docs[0].to_dict()) if docs else None

    def for_patient(self, patient_id: str) -> list[Schedule]:
        newest: dict[str, Schedule] = {}
        for doc in self.col.where("patient_id", "==", patient_id).get():
            s = Schedule.model_validate(doc.to_dict())
            if s.schedule_id not in newest or s.version > newest[s.schedule_id].version:
                newest[s.schedule_id] = s
        return sorted(newest.values(), key=lambda s: s.created_at, reverse=True)

    def delete(self, schedule_id: str) -> bool:
        docs = list(self.col.where("schedule_id", "==", schedule_id).stream())
        for d in docs:
            d.reference.delete()
        return bool(docs)


def make_repo() -> ScheduleRepo:
    if os.environ.get("STORE") == "firestore":
        return FirestoreScheduleRepo()
    return JsonScheduleRepo(Path(os.environ.get("LOCAL_DB", ROOT / ".localdb")))
