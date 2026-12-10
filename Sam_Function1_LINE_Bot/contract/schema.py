"""Shared data contract between F1 (Prepare) and F2 (Remind and check).

F1 writes `Schedule` documents, the family approves them, F2 reads only approved ones
and writes `CheckResult` documents. Both teams import this file; neither changes it alone.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Slot = Literal["morning", "noon", "evening", "bedtime"]
SLOTS: tuple[Slot, ...] = ("morning", "noon", "evening", "bedtime")
Meal = Literal["before", "after", "none"]
Status = Literal["correct", "wrong_pill", "missing", "extra", "unsure"]
ProblemKind = Literal["wrong_pill", "missing", "extra", "unsure"]

PILL_CLASSES_PATH = Path(__file__).parent / "pill_classes.json"


class Appearance(BaseModel):
    shape: str | None = None
    color: str | None = None
    imprint: str | None = None
    image_urls: list[str] = Field(default_factory=list)


class Drug(BaseModel):
    drug_id: str  # d1, d2, ... in bag order
    name: str  # exactly as printed on the bag
    name_en: str | None = None  # from TFDA when verified
    tfda_permit: str | None = None
    verified: bool = False  # true only when the TFDA lookup matched
    pills_per_dose: int | None = Field(default=None, ge=1)
    slots: list[Slot] | None = None  # null = not printed on the bag
    meal: Meal | None = None
    appearance: Appearance = Field(default_factory=Appearance)
    pill_class: str | None = None  # set by the family at approval, one of pill_classes.json


class Schedule(BaseModel):
    schedule_id: str
    patient_id: str
    version: int = Field(ge=1)
    approved: bool = False
    approved_by: str | None = None
    approved_at: datetime | None = None
    created_at: datetime
    drugs: list[Drug]
    flags: list[str] = Field(default_factory=list)  # e.g. "d2: name not in TFDA lookup"


class Detection(BaseModel):
    pill_class: str
    confidence: float = Field(ge=0, le=1)
    box: tuple[float, float, float, float]  # x1, y1, x2, y2, normalized to 0..1


class Problem(BaseModel):
    """One machine-readable problem, so apps can phrase it in any language."""

    kind: ProblemKind
    pill_class: str | None = None
    expected: int | None = None
    found: int | None = None
    belongs_to: list[Slot] = Field(default_factory=list)  # for wrong_pill: slots it is really for


class CheckResult(BaseModel):
    check_id: str
    patient_id: str
    schedule_id: str
    schedule_version: int
    slot: Slot
    checked_at: datetime
    status: Status
    details: list[str]  # short plain English, one per problem
    problems: list[Problem] = Field(default_factory=list)
    detections: list[Detection] = Field(default_factory=list)
    alert_family: bool


def load_pill_classes() -> list[str]:
    """Class names the F2 detector knows, in YOLO class order."""
    return json.loads(PILL_CLASSES_PATH.read_text(encoding="utf-8"))


def expected_for_slot(schedule: Schedule, slot: Slot) -> dict[str, int]:
    """Pills expected at `slot`, as {pill_class: count}.

    Raises ValueError instead of guessing when the schedule is not approved or a drug
    taken in this slot has no pill_class or pills_per_dose.
    """
    if not schedule.approved:
        raise ValueError(f"schedule {schedule.schedule_id} v{schedule.version} is not approved")
    expected: dict[str, int] = {}
    for drug in schedule.drugs:
        if not drug.slots or slot not in drug.slots:
            continue
        if drug.pill_class is None or drug.pills_per_dose is None:
            raise ValueError(f"{drug.drug_id} ({drug.name}) has no pill_class or pills_per_dose")
        expected[drug.pill_class] = expected.get(drug.pill_class, 0) + drug.pills_per_dose
    return expected


def class_slots(schedule: Schedule) -> dict[str, list[Slot]]:
    """For each pill_class in the schedule, the slots it is taken in (in day order)."""
    out: dict[str, list[Slot]] = {}
    for drug in schedule.drugs:
        if drug.pill_class and drug.slots:
            have = out.setdefault(drug.pill_class, [])
            have.extend(s for s in drug.slots if s not in have)
    return {c: sorted(s, key=SLOTS.index) for c, s in out.items()}
