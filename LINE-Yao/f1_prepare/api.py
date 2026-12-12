"""F1 Prepare endpoints. The bag photo lives only in memory for the length of the request."""

import json
from functools import lru_cache

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError

from contract.schema import Schedule, load_pill_classes
from f1_prepare import prepare, quota, vlm
from f1_prepare.ocr_fallback import LayoutReview
from f1_prepare.store import ScheduleRepo, make_repo
from f1_prepare.tfda import TfdaLookup

MAX_PHOTO_BYTES = 10 * 1024 * 1024
router = APIRouter(tags=["F1 Prepare"])


@lru_cache
def get_repo() -> ScheduleRepo:
    return make_repo()


@lru_cache
def get_lookup() -> TfdaLookup:
    return TfdaLookup.load()


def get_extractor():
    return vlm.extract_drugs


@router.get("/status/f1")
def status() -> dict:
    """Which bag reader is active and which models still have free quota. The key is never returned.
    "demo" ignores the photo; `available_in` is seconds until a used-up model can be tried again."""
    cool = quota.cooldowns()
    return {"bag_reader": vlm.mode(),
            "models": [{"id": m, "available_in": round(cool.remaining(m))} for m in vlm.model_chain()]}


@router.get("/pill_classes")
def pill_classes() -> list[str]:
    return load_pill_classes()


@router.get("/pill_classes/info")
def pill_class_info() -> list[dict]:
    """Each pill type the camera knows, with its TFDA permit and display names (contract file
    owned by F2), so the review screen can pre-select the type whose permit matches the drug.
    "selectable": false marks other_pill, which the camera reports but no drug may be given."""
    path = prepare.PILL_CLASS_INFO
    info = {c["class"]: c for c in json.loads(path.read_text(encoding="utf-8"))} if path.exists() else {}
    return [info.get(c, {"class": c}) for c in load_pill_classes()]


@router.post("/schedule/extract")
async def extract(
    photo: UploadFile = File(...), patient_id: str = Form(..., min_length=1),
    repo: ScheduleRepo = Depends(get_repo), lookup: TfdaLookup = Depends(get_lookup),
    extract_drugs=Depends(get_extractor),
) -> Schedule:
    image = await photo.read(MAX_PHOTO_BYTES + 1)
    if len(image) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "photo is larger than 10 MB")
    try:
        vlm.image_mime(image)
        raw = extract_drugs(image)
    except vlm.VLMUnavailable as e:
        raise HTTPException(503, f"bag reader unavailable: {e}")
    except vlm.VLMQuota as e:  # subclass of VLMError, so it must come first
        raise HTTPException(429, str(e), headers={"Retry-After": str(round(e.retry_after))})
    except vlm.VLMError as e:
        raise HTTPException(502, str(e))
    except LayoutReview as e:
        raise HTTPException(422, detail={"message": str(e), "ocr_text": e.text,
                                         "gemini_reason": e.gemini_reason},
                            headers={"Cache-Control": "no-store"})
    except ValueError as e:  # not an image, or the model's JSON did not fit the schema
        raise HTTPException(422, str(e))
    if not raw:
        raise HTTPException(422, "no medicines found on the photo")
    schedule = prepare.draft(raw, patient_id, lookup)
    repo.save(schedule)
    return schedule


@router.get("/schedule")
def list_schedules(patient_id: str, repo: ScheduleRepo = Depends(get_repo)) -> list[Schedule]:
    return repo.for_patient(patient_id)


@router.get("/schedule/{schedule_id}")
def get_schedule(schedule_id: str, repo: ScheduleRepo = Depends(get_repo)) -> Schedule:
    schedule = repo.latest(schedule_id)
    if schedule is None:
        raise HTTPException(404, "no such schedule")
    return schedule


@router.post("/schedule/{schedule_id}/approve")
def approve(schedule_id: str, approval: prepare.Approval, repo: ScheduleRepo = Depends(get_repo)) -> Schedule:
    current = get_schedule(schedule_id, repo)
    try:
        approved = prepare.approve(current, approval)
    except prepare.ApprovalError as e:
        raise HTTPException(422, {"problems": e.problems})
    except ValidationError as e:
        raise HTTPException(422, {"problems": [err["msg"] for err in e.errors()]})
    repo.save(approved)
    return approved


@router.delete("/schedule/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: str, repo: ScheduleRepo = Depends(get_repo)) -> None:
    """Every version goes. If it was the one in use, the elder falls back to the newest other
    approved schedule, or to none. Check results are kept; the family deletes those separately."""
    if not repo.delete(schedule_id):
        raise HTTPException(404, f"no schedule {schedule_id}")


@router.get("/label-reader", include_in_schema=False)
def label_reader_page():
    from fastapi.responses import FileResponse
    from pathlib import Path
    return FileResponse(Path(__file__).with_name("label_reader.html"), media_type="text/html")
