"""Unit tests for experiments/tuned_rules.py covering categories (a)-(e) with made-up text."""
import sys
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = EXP_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from tuned_rules import parse_tuned


def test_cat_a_normalization_and_ocr_confusions():
    drugs = parse_tuned("藥名：DEMOXY TABLETS 10MG\n每 日 兩 欣 早 上 、 晚 上 飯 從 每 次 1 粘")
    assert len(drugs) == 1
    assert drugs[0].name == "DEMOXY TABLETS 10MG"
    assert drugs[0].pills_per_dose == 1
    assert drugs[0].slots == ["morning", "evening"]
    assert drugs[0].meal == "after"


def test_cat_b_dose_phrases():
    assert parse_tuned("藥名：ALPHA CAPSULES 25MG\n每回2顆")[0].pills_per_dose == 2
    assert parse_tuned("藥名：BETA TABLETS 5MG\n2粒/次")[0].pills_per_dose == 2
    assert parse_tuned("藥名：GAMMA TABLETS 10MG\nDosage: 2 tablets each time")[0].pills_per_dose == 2
    assert parse_tuned("藥名：DELTA TABLETS 5MG\n每次半粒")[0].pills_per_dose is None


def test_cat_c_time_words_and_frequency_only_and_legend_ignored():
    d1 = parse_tuned("藥名：EPSILON 5MG\n早晚 每次1粒")[0]
    assert d1.slots == ["morning", "evening"]
    assert d1.pills_per_dose == 1

    d2 = parse_tuned("藥名：ZETA 5MG\n三餐飯後 每次1粒")[0]
    assert d2.slots == ["morning", "noon", "evening"]
    assert d2.meal == "after"

    d3 = parse_tuned("藥名：ETA 5MG\nMorning, Bedtime\n1 TAB each dose")[0]
    assert d3.slots == ["morning", "bedtime"]
    assert d3.pills_per_dose == 1

    d4 = parse_tuned(
        "藥名：THETA 5MG\n每日三次 每次1粒\n早上 Morning | 中午 Noon | 晚上 Evening | 睡前 Bedtime"
    )[0]
    assert d4.slots is None
    assert d4.pills_per_dose == 1


def test_cat_d_meal_words():
    assert parse_tuned("藥名：IOTA 5MG\n1 TAB each dose AC")[0].meal == "before"
    assert parse_tuned("藥名：KAPPA 5MG\nTwice daily after meals\n1 tablet each time")[0].meal == "after"


def test_cat_e_header_skip_companion_merge_and_numbered_table():
    d_hdr = parse_tuned("藥品名稱 / 含量 單位 數量 天份\nLAMBDA TABLETS 50MG\n每次1粒")
    assert len(d_hdr) == 1
    assert d_hdr[0].name == "LAMBDA TABLETS 50MG"
    assert d_hdr[0].pills_per_dose == 1

    d_comp = parse_tuned(
        "學名：Demo ingredient 5mg/TAB\n中文名：範例錠\n商品名：OMEGA TABLETS 5MG\n每次1粒"
    )
    assert len(d_comp) == 1
    assert d_comp[0].name == "OMEGA TABLETS 5MG"
    assert d_comp[0].pills_per_dose == 1

    d_tbl = parse_tuned(
        "1.SIGMA TABLETS 10MG 早、睡前 飯後\n"
        "一日4次 間隔4-6小時\n"
        "2.TAU CAPSULES 20MG 每日三餐飯前\n"
        "每日2-3次"
    )
    assert len(d_tbl) == 2
    assert d_tbl[0].name.startswith("SIGMA TABLETS 10MG")
    assert d_tbl[0].slots == ["morning", "bedtime"]
    assert d_tbl[0].meal == "after"
    assert d_tbl[1].name.startswith("TAU CAPSULES 20MG")
    assert d_tbl[1].slots == ["morning", "noon", "evening"]
    assert d_tbl[1].meal == "before"
