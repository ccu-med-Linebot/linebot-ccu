"""Draft a Schedule from extracted drugs, and apply the family's approval."""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from contract.schema import Appearance, Drug, Meal, Schedule, Slot, load_pill_classes
from f1_prepare.check_fields import check_fields
from f1_prepare.tfda import TfdaLookup, verify
from f1_prepare.vlm import RawDrug


def draft(raw: list[RawDrug], patient_id: str, lookup: TfdaLookup) -> Schedule:
    """Version 1, approved=false. Values the bag did not print stay null."""
    drugs, flags = [], []
    for i, r in enumerate(raw, start=1):
        r, warnings = check_fields(r)
        flags.extend(f"d{i}: {warning}" for warning in warnings)
        drug = Drug(
            drug_id=f"d{i}", name=r.name, pills_per_dose=r.pills_per_dose, slots=r.slots, meal=r.meal,
            appearance=Appearance(color=r.color, shape=r.shape),
        )
        if r.instructions and None in (r.pills_per_dose, r.slots, r.meal):
            flags.append(f"d{i}: printed: {r.instructions}")  # so the family can fill the gaps from the original text
        flags += verify(drug, lookup)
        drugs.append(drug)
    return Schedule(
        schedule_id=f"sch_{uuid.uuid4().hex[:8]}", patient_id=patient_id, version=1,
        created_at=datetime.now(timezone.utc), drugs=drugs, flags=flags,
    )


class DrugEdit(BaseModel):
    """Only the fields the family sent are applied; sending null clears a field."""

    drug_id: str
    name: str | None = None
    pills_per_dose: int | None = Field(default=None, ge=1)
    slots: list[Slot] | None = None
    meal: Meal | None = None
    pill_class: str | None = None


class Approval(BaseModel):
    approved_by: str
    edits: list[DrugEdit] = []
    remove: list[str] = []  # drug_ids that were read off the bag by mistake


class ApprovalError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


PILL_CLASS_INFO = Path(__file__).resolve().parent.parent / "contract" / "pill_class_info.json"


def selectable_pill_classes() -> set[str]:
    """Pill types a drug may be given. Not "other_pill": that is what the camera says for a
    pill that is none of the known ones, so a drug mapped to it could never be checked."""
    info = json.loads(PILL_CLASS_INFO.read_text(encoding="utf-8")) if PILL_CLASS_INFO.exists() else []
    hidden = {c["class"] for c in info if c.get("selectable") is False}
    return set(load_pill_classes()) - hidden


def approve(current: Schedule, approval: Approval, *, require_pill_class: bool = True) -> Schedule:
    """Next version with the edits applied, approved=true. Raises ApprovalError instead of saving gaps."""
    drugs = {d.drug_id: d.model_copy(deep=True) for d in current.drugs if d.drug_id not in approval.remove}
    problems = []
    for edit in approval.edits:
        if edit.drug_id not in drugs:
            problems.append(f"{edit.drug_id}: no such drug")
            continue
        for field in edit.model_fields_set - {"drug_id"}:
            setattr(drugs[edit.drug_id], field, getattr(edit, field))

    known = selectable_pill_classes()
    for d in drugs.values():
        if d.pill_class is not None and d.pill_class not in known:
            problems.append(f"{d.drug_id}: unknown pill_class {d.pill_class!r}")
        if d.slots is None:
            problems.append(f"{d.drug_id}: set when to take it (use an empty list if only as needed)")
        elif d.slots:
            if d.pills_per_dose is None:
                problems.append(f"{d.drug_id}: pills_per_dose is missing")
            if require_pill_class and d.pill_class is None:
                problems.append(f"{d.drug_id}: pill_class is missing")
    if not approval.approved_by.strip():
        problems.append("approved_by is empty")
    if problems:
        raise ApprovalError(problems)

    resolved = set()
    for edit in approval.edits:
        drug = drugs[edit.drug_id]
        if "pills_per_dose" in edit.model_fields_set and drug.pills_per_dose is not None:
            resolved.add(f"{drug.drug_id}: quantity per dose missing or invalid")
        if "meal" in edit.model_fields_set and drug.meal is not None:
            resolved.add(f"{drug.drug_id}: meal timing missing or unclear")

    return Schedule.model_validate(current.model_copy(update={
        "version": current.version + 1, "approved": True, "approved_by": approval.approved_by.strip(),
        "approved_at": datetime.now(timezone.utc), "drugs": list(drugs.values()),
        "flags": [f for f in current.flags if f.split(":", 1)[0] in drugs and f not in resolved],
    }).model_dump())
