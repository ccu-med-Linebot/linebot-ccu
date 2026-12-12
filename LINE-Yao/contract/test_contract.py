import json
from pathlib import Path

import pytest

from contract.schema import CheckResult, Schedule, class_slots, expected_for_slot, load_pill_classes

FIX = Path(__file__).parent / "fixtures"


def schedule() -> Schedule:
    return Schedule.model_validate_json((FIX / "schedule_example.json").read_text(encoding="utf-8"))


def test_fixtures_validate_and_use_known_classes():
    s = schedule()
    CheckResult.model_validate_json((FIX / "check_example.json").read_text(encoding="utf-8"))
    assert {d.pill_class for d in s.drugs} <= set(load_pill_classes())


def test_expected_for_slot():
    s = schedule()
    assert expected_for_slot(s, "morning") == {"norvasc_5mg": 1, "voren_50mg": 1, "plavix_75mg": 1}
    assert expected_for_slot(s, "evening") == {"voren_50mg": 1}
    assert expected_for_slot(s, "noon") == {}
    assert class_slots(s)["voren_50mg"] == ["morning", "evening"]


def test_expected_for_slot_refuses_to_guess():
    s = schedule()
    with pytest.raises(ValueError, match="not approved"):
        expected_for_slot(s.model_copy(update={"approved": False}), "morning")
    s.drugs[0].pill_class = None
    with pytest.raises(ValueError, match="d1"):
        expected_for_slot(s, "morning")
    assert expected_for_slot(s, "evening") == {"voren_50mg": 1}  # d1 is not taken in the evening


def test_class_info_matches_class_list():
    info = json.loads((Path(__file__).parent / "pill_class_info.json").read_text(encoding="utf-8"))
    assert [c["class"] for c in info] == load_pill_classes()
    assert all(c["name_zh"] and c["name_en"] for c in info)
    assert all(c["permit"] for c in info if c.get("selectable", True))  # other_pill alone has none
