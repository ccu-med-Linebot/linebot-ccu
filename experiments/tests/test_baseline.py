"""Unit tests for experiments/run_baseline.py (Step 9b)."""
import sys
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = EXP_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from run_baseline import parse_baseline


def test_anchor_and_directions():
    drugs = parse_baseline("藥名：NORVASC TABLETS 5MG\n每日兩次 早上、晚上飯後 每次1粒")
    assert len(drugs) == 1
    d = drugs[0]
    assert d.name == "NORVASC TABLETS 5MG"
    assert d.pills_per_dose == 1
    assert d.slots == ["morning", "evening"]
    assert d.meal == "after"


def test_product_fallback_without_anchor():
    drugs = parse_baseline("看診日期 115/12/11\nLIPITOR 20mg\n每次1粒")
    assert len(drugs) == 1
    assert drugs[0].name == "LIPITOR 20mg"
    assert drugs[0].pills_per_dose == 1


def test_multiple_drugs_separate_blocks():
    drugs = parse_baseline("藥名：A 5mg\n每次1粒\n藥名：B 10mg\n每次2粒")
    assert len(drugs) == 2
    assert drugs[0].name == "A 5mg"
    assert drugs[0].pills_per_dose == 1
    assert drugs[1].name == "B 10mg"
    assert drugs[1].pills_per_dose == 2


def test_conflicting_doses_give_null():
    drugs = parse_baseline("藥名：A 5mg\n每次1粒 每次2粒")
    assert len(drugs) == 1
    assert drugs[0].pills_per_dose is None


def test_unknown_line_ignored_without_error():
    drugs = parse_baseline("看診日期 115/12/11\n藥名：A 5mg\n診所備註 XYZ")
    assert len(drugs) == 1
    assert drugs[0].name == "A 5mg"
    assert drugs[0].pills_per_dose is None


def test_adjacent_anchor_lines_merge_into_one_drug():
    drugs = parse_baseline("藥名：十全錠10毫克\nDrug Name SUWEIDA TABLETS 10MG\n每次1粒")
    assert len(drugs) == 1
    assert drugs[0].name == "SUWEIDA TABLETS 10MG"
    assert drugs[0].pills_per_dose == 1


def test_empty_text_gives_no_drugs():
    assert parse_baseline("") == []
    assert parse_baseline("   \n  ") == []
    assert parse_baseline(None) == []
