"""Unit tests for experiments/score.py (Step 10)."""
import math
import sys
from pathlib import Path

import pytest

EXP_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = EXP_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from score import (
    build_summary,
    cluster_bootstrap_diff,
    evaluate_dataset,
    grade_field,
    holm,
    match,
    mcnemar_exact,
    meal_none_to_blank,
    name_cer,
    name_correct,
    name_found,
)


def test_grade_field_null_value_and_slots():
    assert grade_field("pills_per_dose", None, "") == "correct"
    assert grade_field("meal", None, "") == "correct"
    assert grade_field("slots", None, "") == "correct"

    assert grade_field("pills_per_dose", 1, "") == "wrong"
    assert grade_field("meal", "after", "") == "wrong"
    assert grade_field("slots", ["morning"], "") == "wrong"

    assert grade_field("pills_per_dose", None, "1") == "abstain"
    assert grade_field("meal", None, "after") == "abstain"
    assert grade_field("slots", None, "morning") == "abstain"

    assert grade_field("slots", ["noon", "morning"], "morning;noon") == "correct"


def test_name_correct_and_trailing_space():
    assert name_correct("Norvasc 5mg", "", "NORVASC TABLETS 5MG") is True
    assert name_correct("Norvasc 10mg", "", "NORVASC TABLETS 5MG") is False
    assert name_correct('TOPIMO TABLETS 2MG "S.C." (PIMOZIDE)', "", 'TOPIMO TABLETS 2MG "S.C." (PIMOZIDE) ') is True


def test_unpaired_prediction_counts_as_extra():
    preds = [{"name": "NORVASC 5MG"}, {"name": "MYSTERY PILL 10MG"}]
    gts = [{"name_zh": "", "name_en": "NORVASC TABLETS 5MG"}]
    pairs, missed, extra = match(preds, gts, threshold=50)
    assert len(pairs) == 1
    assert pairs[0][0] == 0 and pairs[0][1] == 0
    assert missed == []
    assert extra == [1]


def test_name_found_ocr_text():
    ocr = "姓名 王OO\nNORVASC TABLETS 5MG 每次1粒"
    assert name_found(ocr, "", "NORVASC TABLETS 5MG", threshold=90) is True
    assert name_found(ocr, "", "LIPITOR 20MG", threshold=90) is False


def test_name_cer():
    assert name_cer("NORVASC TABLETS 5MG", "", "NORVASC TABLETS 5MG") == 0.0
    assert name_cer("K0JAR 25MG", "", "KOJAR 25MG") == pytest.approx(0.2)
    # Uses the closer of name_zh / name_en
    assert name_cer("安壓得寧錠5毫克", "安壓得寧錠5毫克", "AMNDILINE TABLETS 5MG") == 0.0


def test_meal_none_vs_blank_gt_wrong_and_counted():
    assert grade_field("meal", "none", "") == "wrong"

    gt_by_img = {
        "mock_labels/X1.png": [{
            "image": "mock_labels/X1.png",
            "source": "mock_digital",
            "label_id": "X1",
            "drug_no": "1",
            "name_zh": "",
            "name_en": "NORVASC TABLETS 5MG",
            "pills_per_dose": "1",
            "slots": "morning",
            "meal": "",
            "format": "F1",
            "direction_type": "no_meal",
            "time_style": "",
            "condition": "digital",
        }]
    }
    raw_by_method = {
        "gemini": {
            "mock_labels/X1.png": {
                "image": "mock_labels/X1.png",
                "ok": True,
                "drugs": [{
                    "name": "NORVASC TABLETS 5MG",
                    "pills_per_dose": 1,
                    "slots": ["morning"],
                    "meal": "none",
                    "color": None,
                    "shape": None,
                    "instructions": None,
                    "printed_name_en": None,
                    "reader_flags": [],
                }],
            }
        }
    }
    _, drug_records, image_records = evaluate_dataset(gt_by_img, raw_by_method, pair_threshold=50)
    summary = build_summary(drug_records, image_records)
    raw_row = summary[(summary["stage"] == "raw") & (summary["source"] == "mock_digital")].iloc[0]
    assert raw_row["meal_wrong_pct"] == pytest.approx(100.0)
    assert raw_row["meal_none"] == 1

    transformed = meal_none_to_blank(raw_by_method)
    assert raw_by_method["gemini"]["mock_labels/X1.png"]["drugs"][0]["meal"] == "none"
    assert transformed["gemini"]["mock_labels/X1.png"]["drugs"][0]["meal"] is None
    _, recs_t, _ = evaluate_dataset(gt_by_img, transformed, pair_threshold=50)
    raw_t = [r for r in recs_t if r["stage"] == "raw"][0]
    assert raw_t["outcomes"]["meal"] == "correct"
    assert raw_t["fully_correct"] is True


def test_mcnemar_exact_and_holm():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(10, 0) == pytest.approx(2.0 / 1024.0)
    assert mcnemar_exact(3, 3) == 1.0
    assert holm([0.01, 0.04]) == pytest.approx([0.02, 0.04])


def test_cluster_bootstrap_diff_reproducible_and_clustered():
    # Two images of 10 identical drugs each: unclustered bootstrap would yield CI ~ [-45, +45],
    # whereas keeping all drugs of a resampled image together yields {-100, 0, +100} -> CI [-100, +100].
    rows = [("img1", True, False)] * 10 + [("img2", False, True)] * 10
    res1 = cluster_bootstrap_diff(rows, n_boot=2000, seed=2026)
    res2 = cluster_bootstrap_diff(rows, n_boot=2000, seed=2026)
    assert res1 == res2
    obs, lo, hi = res1
    assert obs == pytest.approx(0.0)
    assert lo == pytest.approx(-100.0)
    assert hi == pytest.approx(100.0)
