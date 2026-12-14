"""Score medicine-bag reader outputs against ground_truth.csv and write result CSVs."""
import argparse
import copy
import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from rapidfuzz import distance, fuzz

from common import DATA, ROOT, SAM, setup, wilson

if str(SAM) not in sys.path:
    sys.path.insert(0, str(SAM))

from f1_prepare import check_fields, names, vlm

RESULTS = ROOT / "experiments" / "results"
# Deviation #28 (2026-12-14): `tesseract` (Sam's layout parser) is no longer scored or reported.
# Deviation #33 (2026-12-14): main report focuses on 3 configurations (gemini, tesseract_tuned, combined);
# COMPARATORS uses `tesseract_tuned`, while `tesseract_base` stays in MAIN_METHODS/ALL_METHODS for `secondary.csv` (footnote) and `fresh_check`.
MAIN_METHODS = ("gemini", "tesseract_base", "tesseract_tuned", "combined")
ALL_METHODS = ("gemini", "tesseract_base", "tesseract_tuned", "combined", "gemini_r2", "gemini_r3")
COMPARATORS = ("tesseract_tuned",)
DISPLAY_NAMES = {
    "tesseract_base": "Tesseract (pre-registered)",
    "tesseract_tuned": "Tesseract (tuned on test labels)",
}
FIELDS = ("name", "pills_per_dose", "slots", "meal")
SOURCES = ("mock_digital", "mock_photo", "group_photo", "web_photo")


def _get_attr(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def _gt_names(gt):
    if isinstance(gt, dict):
        zh, en = gt.get("name_zh", "") or "", gt.get("name_en", "") or ""
    elif isinstance(gt, (tuple, list)):
        zh, en = gt[0] or "", gt[1] or ""
    else:
        zh, en = "", gt or ""
    return [n for n in (zh, en) if n and str(n).strip()]


def name_correct(pred_name: str, gt_zh: str, gt_en: str) -> bool:
    """True when pred tokens cover a non-empty GT name's tokens and strengths match."""
    pred_name = pred_name or ""
    pred_tokens = set(names.normalize(pred_name).split())
    pred_strength = names.strength(pred_name)
    for gt_name in _gt_names((gt_zh, gt_en)):
        gt_tokens = set(names.normalize(gt_name).split())
        if gt_tokens and gt_tokens.issubset(pred_tokens) and pred_strength == names.strength(gt_name):
            return True
    return False


def name_cer(pred_name: str, gt_zh: str, gt_en: str) -> float:
    """Minimum normalized Levenshtein distance between normalized pred and non-empty GT names."""
    pred_key = names.normalize(pred_name or "")
    gt_list = _gt_names((gt_zh, gt_en))
    if not gt_list:
        return 1.0
    return min(distance.Levenshtein.normalized_distance(pred_key, names.normalize(g)) for g in gt_list)


def name_found(ocr_text: str | None, gt_zh: str, gt_en: str, threshold: float = 90) -> bool:
    """True when any non-empty GT name matches normalized ocr_text with partial_ratio >= threshold."""
    if not ocr_text:
        return False
    ocr_key = names.normalize(ocr_text)
    if not ocr_key:
        return False
    for gt_name in _gt_names((gt_zh, gt_en)):
        gt_key = names.normalize(gt_name)
        if gt_key and fuzz.partial_ratio(gt_key, ocr_key) >= threshold:
            return True
    return False


def match(preds, gts, threshold: float = 50):
    """Greedy 1-to-1 pairing by max normalized token_set_ratio >= threshold."""
    candidates = []
    for p_idx, pred in enumerate(preds):
        pred_key = names.normalize(_get_attr(pred, "name", "") or "")
        for g_idx, gt in enumerate(gts):
            gt_list = _gt_names(gt)
            if not pred_key or not gt_list:
                score = 0.0
            else:
                score = max(
                    (fuzz.token_set_ratio(pred_key, names.normalize(gn)) for gn in gt_list if names.normalize(gn)),
                    default=0.0,
                )
            if score >= threshold:
                candidates.append((score, p_idx, g_idx))

    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    used_p, used_g, pairs = set(), set(), []
    for score, p_idx, g_idx in candidates:
        if p_idx not in used_p and g_idx not in used_g:
            used_p.add(p_idx)
            used_g.add(g_idx)
            pairs.append((p_idx, g_idx, float(score)))

    missed = [i for i in range(len(gts)) if i not in used_g]
    extra = [i for i in range(len(preds)) if i not in used_p]
    return pairs, missed, extra


def _parse_slots(val) -> set[str]:
    if not val:
        return set()
    if isinstance(val, str):
        return {s.strip() for s in val.split(";") if s.strip()}
    return {str(s).strip() for s in val if str(s).strip()}


def grade_field(field: str, pred, gt) -> str:
    """Grade one field as 'correct', 'abstain', or 'wrong'."""
    if field == "name":
        p_name = _get_attr(pred, "name", "") if isinstance(pred, dict) or hasattr(pred, "name") else (pred or "")
        if isinstance(gt, dict):
            zh, en = gt.get("name_zh", ""), gt.get("name_en", "")
        elif isinstance(gt, (tuple, list)):
            zh, en = gt[0], gt[1]
        else:
            zh, en = "", gt or ""
        return "correct" if name_correct(p_name, zh, en) else "wrong"

    if field == "pills_per_dose":
        gt_val = None if gt in (None, "") else int(gt)
        pred_val = None if pred in (None, "") else int(pred)
        if gt_val is None:
            return "correct" if pred_val is None else "wrong"
        if pred_val is None:
            return "abstain"
        return "correct" if pred_val == gt_val else "wrong"

    if field == "slots":
        gt_set = _parse_slots(gt)
        pred_set = _parse_slots(pred)
        if not gt_set:
            return "correct" if not pred_set else "wrong"
        if not pred_set:
            return "abstain"
        return "correct" if pred_set == gt_set else "wrong"

    if field == "meal":
        gt_val = str(gt).strip() if gt not in (None, "") else None
        pred_val = str(pred).strip() if pred not in (None, "") else None
        if gt_val is None:
            return "correct" if pred_val is None else "wrong"
        if pred_val is None:
            return "abstain"
        return "correct" if pred_val == gt_val else "wrong"

    raise ValueError(f"Unknown field: {field}")


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact binomial McNemar p-value using math.comb."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2.0 * tail)


def holm(pvalues: list[float]) -> list[float]:
    """Holm-Bonferroni step-down adjusted p-values in the original order."""
    m = len(pvalues)
    if m == 0:
        return []
    indexed = sorted(enumerate(pvalues), key=lambda x: x[1])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, (orig_idx, pval) in enumerate(indexed):
        val = min(1.0, (m - rank) * pval)
        running_max = max(running_max, val)
        adjusted[orig_idx] = running_max
    return adjusted


def cluster_bootstrap_diff(rows, n_boot: int = 10000, seed: int = 2026) -> tuple[float, float, float]:
    """95% cluster-bootstrap percentile CI for paired accuracy difference (A - B, in %)."""
    if not rows:
        return (math.nan, math.nan, math.nan)
    clusters = defaultdict(lambda: [0, 0, 0])
    total_a = total_b = total_n = 0
    for row in rows:
        if isinstance(row, dict):
            img, a, b = row["image"], int(bool(row["a_correct"])), int(bool(row["b_correct"]))
        else:
            img, a, b = row[0], int(bool(row[1])), int(bool(row[2]))
        clusters[img][0] += a
        clusters[img][1] += b
        clusters[img][2] += 1
        total_a += a
        total_b += b
        total_n += 1

    if total_n == 0:
        return (math.nan, math.nan, math.nan)

    keys = sorted(clusters.keys())
    a_arr = np.array([clusters[k][0] for k in keys], dtype=np.float64)
    b_arr = np.array([clusters[k][1] for k in keys], dtype=np.float64)
    n_arr = np.array([clusters[k][2] for k in keys], dtype=np.float64)
    m = len(keys)

    obs = 100.0 * (total_a - total_b) / total_n
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, m, size=(n_boot, m))
    boot_diffs = 100.0 * (a_arr[idx].sum(axis=1) - b_arr[idx].sum(axis=1)) / n_arr[idx].sum(axis=1)
    low, high = np.percentile(boot_diffs, [2.5, 97.5])
    return (float(obs), float(low), float(high))


def apply_checked_stage(raw_drugs: list[dict]) -> list[dict]:
    """Run check_fields on each drug dict, dropping any drug that raises ValueError."""
    out = []
    for d in raw_drugs:
        try:
            rd = vlm.ReaderDrug.model_validate(d)
            cleaned, _ = check_fields.check_fields(rd)
            out.append(cleaned.model_dump())
        except ValueError:
            continue
    return out


def load_ground_truth(source_filter=None, labels_filter=None):
    """Load ground_truth.csv grouped by image and ordered deterministically."""
    rows = list(csv.DictReader((DATA / "ground_truth.csv").open("r", encoding="utf-8", newline="")))
    wanted = {x.strip() for x in labels_filter.split(",") if x.strip()} if labels_filter else None
    by_img = defaultdict(list)
    for r in rows:
        if source_filter and r["source"] != source_filter:
            continue
        if wanted is not None and r["label_id"] not in wanted:
            continue
        by_img[r["image"]].append(r)
    return dict(by_img)


def load_raw_results(method: str, images: set[str]) -> dict[str, dict]:
    """Load saved JSON results for one method filtered to the active images."""
    mdir = RESULTS / "raw" / method
    if not mdir.exists():
        return {}
    out = {}
    for p in sorted(mdir.glob("*.json")):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("image") in images:
            out[rec["image"]] = rec
    return out


def _fmt_gt_val(field: str, gt_row: dict) -> str:
    if field == "name":
        return " | ".join(_gt_names(gt_row))
    return gt_row.get(field, "")


def _fmt_pred_val(field: str, pred_dict: dict) -> str:
    val = pred_dict.get(field)
    if val is None:
        return ""
    if field == "slots":
        return ";".join(val)
    return str(val)


def evaluate_dataset(gt_by_img: dict[str, list[dict]], raw_by_method: dict[str, dict[str, dict]], pair_threshold: float):
    """Evaluate all methods × stages on gt_by_img; return per_field rows and drug/image records."""
    per_field_rows = []
    drug_records = []   # one per (method, stage, gt_drug)
    image_records = []  # one per (method, stage, image)

    for method, rec_map in raw_by_method.items():
        if not rec_map:
            continue
        for stage in ("raw", "checked"):
            for image in sorted(gt_by_img.keys()):
                if image not in rec_map:
                    continue
                rec = rec_map[image]
                gts = gt_by_img[image]
                src = gts[0]["source"]

                raw_drugs = rec.get("drugs") or []
                preds = raw_drugs if stage == "raw" else apply_checked_stage(raw_drugs)
                failed = (not rec.get("ok", False)) or (len(preds) == 0)

                pairs, missed, extra = match(preds, gts, threshold=pair_threshold)
                paired_by_gt = {g_idx: (p_idx, score) for p_idx, g_idx, score in pairs}

                img_all_correct = (not rec.get("ok", False)) is False and len(missed) == 0 and len(extra) == 0

                for g_idx, gt in enumerate(gts):
                    if g_idx in paired_by_gt:
                        p_idx, _ = paired_by_gt[g_idx]
                        pred = preds[p_idx]
                        outcomes = {}
                        cer = name_cer(pred.get("name", ""), gt["name_zh"], gt["name_en"])
                        for field in FIELDS:
                            if field == "name":
                                out = grade_field("name", pred, gt)
                            else:
                                out = grade_field(field, pred.get(field), gt[field])
                            outcomes[field] = out
                            per_field_rows.append({
                                "method": method,
                                "stage": stage,
                                "source": src,
                                "image": image,
                                "label_id": gt["label_id"],
                                "drug_no": gt["drug_no"],
                                "field": field,
                                "gt_value": _fmt_gt_val(field, gt),
                                "pred_value": _fmt_pred_val(field, pred),
                                "outcome": out,
                                "name_cer": f"{cer:.6f}" if field == "name" else "",
                            })
                        fully = all(outcomes[f] == "correct" for f in FIELDS)
                        if not fully:
                            img_all_correct = False
                        is_meal_none = pred.get("meal") == "none" and gt["meal"] == ""
                        drug_records.append({
                            "method": method,
                            "stage": stage,
                            "source": src,
                            "condition": gt["condition"],
                            "format": gt["format"],
                            "direction_type": gt["direction_type"],
                            "time_style": gt["time_style"],
                            "image": image,
                            "label_id": gt["label_id"],
                            "drug_no": gt["drug_no"],
                            "paired": True,
                            "fully_correct": fully,
                            "outcomes": outcomes,
                            "name_cer": cer,
                            "meal_none": is_meal_none,
                            "pred": pred,
                            "gt": gt,
                        })
                    else:
                        img_all_correct = False
                        for field in FIELDS:
                            per_field_rows.append({
                                "method": method,
                                "stage": stage,
                                "source": src,
                                "image": image,
                                "label_id": gt["label_id"],
                                "drug_no": gt["drug_no"],
                                "field": field,
                                "gt_value": _fmt_gt_val(field, gt),
                                "pred_value": "",
                                "outcome": "missed",
                                "name_cer": "",
                            })
                        drug_records.append({
                            "method": method,
                            "stage": stage,
                            "source": src,
                            "condition": gt["condition"],
                            "format": gt["format"],
                            "direction_type": gt["direction_type"],
                            "time_style": gt["time_style"],
                            "image": image,
                            "label_id": gt["label_id"],
                            "drug_no": gt["drug_no"],
                            "paired": False,
                            "fully_correct": False,
                            "outcomes": {},
                            "name_cer": math.nan,
                            "meal_none": False,
                            "pred": None,
                            "gt": gt,
                        })

                image_records.append({
                    "method": method,
                    "stage": stage,
                    "source": src,
                    "image": image,
                    "n_gt": len(gts),
                    "n_pred": len(preds),
                    "n_paired": len(pairs),
                    "n_missed": len(missed),
                    "n_extra": len(extra),
                    "fully_correct": img_all_correct and len(gts) > 0,
                    "failure": failed,
                })

    return per_field_rows, drug_records, image_records


def _wilson_dict(prefix: str, k: int, n: int) -> dict:
    pct, lo, hi = wilson(k, n)
    return {f"{prefix}_pct": pct, f"{prefix}_low": lo, f"{prefix}_high": hi}


def build_summary(drug_records: list[dict], image_records: list[dict]) -> pd.DataFrame:
    """Build summary.csv rows per (method, stage, source) plus source='all'."""
    rows = []
    combos = sorted({(r["method"], r["stage"]) for r in image_records})
    for method, stage in combos:
        m_imgs = [r for r in image_records if r["method"] == method and r["stage"] == stage]
        m_drugs = [r for r in drug_records if r["method"] == method and r["stage"] == stage]
        avail_sources = [s for s in SOURCES if any(r["source"] == s for r in m_imgs)]
        for src in avail_sources + ["all"]:
            imgs = m_imgs if src == "all" else [r for r in m_imgs if r["source"] == src]
            drgs = m_drugs if src == "all" else [r for r in m_drugs if r["source"] == src]
            n_img = len(imgs)
            n_gt = len(drgs)
            n_pred = sum(r["n_pred"] for r in imgs)
            n_paired = sum(1 for r in drgs if r["paired"])
            n_missed = n_gt - n_paired
            n_extra = sum(r["n_extra"] for r in imgs)
            n_fully = sum(1 for r in drgs if r["fully_correct"])
            n_img_fully = sum(1 for r in imgs if r["fully_correct"])
            n_fail = sum(1 for r in imgs if r["failure"])
            paired_drgs = [r for r in drgs if r["paired"]]
            cers = [r["name_cer"] for r in paired_drgs if not math.isnan(r["name_cer"])]

            row = {
                "method": method,
                "stage": stage,
                "source": src,
                "n_images": n_img,
                "n_gt_drugs": n_gt,
                "n_pred_drugs": n_pred,
                "n_paired": n_paired,
                "n_missed": n_missed,
                "n_extra": n_extra,
            }
            row.update(_wilson_dict("drug_recall", n_paired, n_gt))
            row.update(_wilson_dict("drug_precision", n_paired, n_pred))
            for field in FIELDS:
                for out_name in ("correct", "abstain", "wrong"):
                    cnt = sum(1 for r in paired_drgs if r["outcomes"][field] == out_name)
                    row.update(_wilson_dict(f"{field}_{out_name}", cnt, n_paired))
            row.update(_wilson_dict("drug_fully_correct", n_fully, n_gt))
            row.update(_wilson_dict("image_fully_correct", n_img_fully, n_img))
            row.update(_wilson_dict("image_failure", n_fail, n_img))
            row["name_cer_mean"] = float(np.mean(cers)) if cers else math.nan
            row["name_cer_median"] = float(np.median(cers)) if cers else math.nan
            row["meal_none"] = sum(1 for r in paired_drgs if r["meal_none"])
            rows.append(row)
    return pd.DataFrame(rows)


def build_text_level(gt_by_img: dict, tess_map: dict, drug_records: list[dict], threshold: float) -> pd.DataFrame:
    """Compare tesseract_text name_found % against gemini raw name_correct % on identical drugs."""
    gem_raw = {
        (r["image"], r["drug_no"]): (r["paired"] and r["outcomes"].get("name") == "correct")
        for r in drug_records
        if r["method"] == "gemini" and r["stage"] == "raw"
    }
    items = []
    for image, gts in sorted(gt_by_img.items()):
        if image not in tess_map:
            continue
        ocr_txt = tess_map[image].get("ocr_text")
        for gt in gts:
            items.append({
                "source": gt["source"],
                "format": gt["format"],
                "found": name_found(ocr_txt, gt["name_zh"], gt["name_en"], threshold=threshold),
                "gem_ok": gem_raw.get((image, gt["drug_no"]), False),
            })

    rows = []
    avail_sources = [s for s in SOURCES if any(it["source"] == s for it in items)]
    for src in avail_sources + (["all"] if items else []):
        sub = items if src == "all" else [it for it in items if it["source"] == src]
        rows.append(_text_row("source", src, sub))
    for fmt in sorted({it["format"] for it in items}):
        sub = [it for it in items if it["format"] == fmt]
        rows.append(_text_row("format", fmt, sub))
    return pd.DataFrame(rows)


def _text_row(group_by: str, group: str, sub: list[dict]) -> dict:
    n = len(sub)
    t_pct, t_lo, t_hi = wilson(sum(1 for it in sub if it["found"]), n)
    g_pct, g_lo, g_hi = wilson(sum(1 for it in sub if it["gem_ok"]), n)
    return {
        "group_by": group_by,
        "group": group,
        "n_drugs": n,
        "tesseract_text_found_pct": t_pct,
        "tesseract_text_found_low": t_lo,
        "tesseract_text_found_high": t_hi,
        "gemini_name_correct_pct": g_pct,
        "gemini_name_correct_low": g_lo,
        "gemini_name_correct_high": g_hi,
    }


def build_breakdown(drug_records: list[dict]) -> pd.DataFrame:
    """Breakdown of drug_fully_correct % and per-field wrong % by 5 moderators."""
    rows = []
    combos = sorted({(r["method"], r["stage"]) for r in drug_records})
    for method, stage in combos:
        drgs = [r for r in drug_records if r["method"] == method and r["stage"] == stage]
        for group_by in ("source", "condition", "format", "direction_type", "time_style"):
            sub_all = [r for r in drgs if r["format"] in ("F5", "F7") and r["time_style"]] if group_by == "time_style" else drgs
            for grp in sorted({r[group_by] for r in sub_all}):
                sub = [r for r in sub_all if r[group_by] == grp]
                n_drugs = len(sub)
                paired = [r for r in sub if r["paired"]]
                n_paired = len(paired)
                pct, lo, hi = wilson(sum(1 for r in sub if r["fully_correct"]), n_drugs)
                row = {
                    "method": method,
                    "stage": stage,
                    "group_by": group_by,
                    "group": grp,
                    "n_drugs": n_drugs,
                    "n_paired": n_paired,
                    "fully_correct_pct": pct,
                    "fully_correct_low": lo,
                    "fully_correct_high": hi,
                }
                for field in FIELDS:
                    w_cnt = sum(1 for r in paired if r["outcomes"][field] == "wrong")
                    row[f"{field}_wrong_pct"] = (100.0 * w_cnt / n_paired) if n_paired else math.nan
                rows.append(row)
    return pd.DataFrame(rows)


def build_digital_vs_photo(drug_records: list[dict]) -> pd.DataFrame:
    """Compare mock_digital vs mock_photo restricted to the label_ids present in mock_photo."""
    cols = [
        "record_type", "method", "stage", "label_id", "n_drugs",
        "digital_fully_correct_pct", "photo_fully_correct_pct", "drop_pct", "agree",
    ]
    photo_lids = sorted({r["label_id"] for r in drug_records if r["source"] == "mock_photo"})
    if not photo_lids:
        return pd.DataFrame(columns=cols)

    rows = []
    combos = sorted({(r["method"], r["stage"]) for r in drug_records})
    for method, stage in combos:
        dig = [
            r for r in drug_records
            if r["method"] == method and r["stage"] == stage and r["source"] == "mock_digital" and r["label_id"] in photo_lids
        ]
        pho = [
            r for r in drug_records
            if r["method"] == method and r["stage"] == stage and r["source"] == "mock_photo"
        ]
        if not dig or not pho:
            continue
        dig_pct = 100.0 * sum(1 for r in dig if r["fully_correct"]) / len(dig)
        pho_pct = 100.0 * sum(1 for r in pho if r["fully_correct"]) / len(pho)
        rows.append({
            "record_type": "summary",
            "method": method,
            "stage": stage,
            "label_id": "all",
            "n_drugs": len(pho),
            "digital_fully_correct_pct": dig_pct,
            "photo_fully_correct_pct": pho_pct,
            "drop_pct": dig_pct - pho_pct,
            "agree": "",
        })
        for lid in photo_lids:
            d_sub = sorted([r for r in dig if r["label_id"] == lid], key=lambda r: int(r["drug_no"]))
            p_sub = sorted([r for r in pho if r["label_id"] == lid], key=lambda r: int(r["drug_no"]))
            d_pct = 100.0 * sum(1 for r in d_sub if r["fully_correct"]) / len(d_sub)
            p_pct = 100.0 * sum(1 for r in p_sub if r["fully_correct"]) / len(p_sub)
            agree = [r["fully_correct"] for r in d_sub] == [r["fully_correct"] for r in p_sub]
            rows.append({
                "record_type": "per_label",
                "method": method,
                "stage": stage,
                "label_id": lid,
                "n_drugs": len(p_sub),
                "digital_fully_correct_pct": d_pct,
                "photo_fully_correct_pct": p_pct,
                "drop_pct": d_pct - p_pct,
                "agree": agree,
            })
    return pd.DataFrame(rows, columns=cols)


def build_time(gt_by_img: dict, raw_by_method: dict[str, dict[str, dict]]) -> pd.DataFrame:
    """Summarize wall-clock seconds per image by method and source."""
    rows = []
    for method, rec_map in raw_by_method.items():
        if not rec_map:
            continue
        by_src = defaultdict(list)
        for image, gts in gt_by_img.items():
            if image not in rec_map:
                continue
            secs = rec_map[image].get("seconds") or []
            if not secs:
                continue
            val = float(statistics.median(secs)) if method == "tesseract" else float(secs[0])
            by_src[gts[0]["source"]].append(val)
        avail = [s for s in SOURCES if by_src[s]]
        for src in avail + (["all"] if avail else []):
            arr = [v for s in avail for v in by_src[s]] if src == "all" else by_src[src]
            rows.append({
                "method": method,
                "source": src,
                "median": float(np.median(arr)),
                "p90": float(np.percentile(arr, 90)),
                "mean": float(np.mean(arr)),
                "min": float(np.min(arr)),
                "max": float(np.max(arr)),
                "n": len(arr),
            })
    return pd.DataFrame(rows)


def _paired_comparison(drug_records: list[dict], method_a: str, method_b: str, stage: str, source: str, pred_fn=None, seed: int = 2026):
    """Compare method_a vs method_b on identical GT drugs (returns stats dict or None)."""
    a_map = {
        (r["image"], r["drug_no"]): r["fully_correct"]
        for r in drug_records
        if r["method"] == method_a and r["stage"] == stage and r["source"] == source and (pred_fn is None or pred_fn(r))
    }
    b_map = {
        (r["image"], r["drug_no"]): r["fully_correct"]
        for r in drug_records
        if r["method"] == method_b and r["stage"] == stage and r["source"] == source and (pred_fn is None or pred_fn(r))
    }
    keys = sorted(set(a_map) & set(b_map))
    if not keys:
        return None
    rows = [(img, a_map[(img, dno)], b_map[(img, dno)]) for img, dno in keys]
    n = len(rows)
    a_cnt = sum(1 for _, a, _ in rows if a)
    b_cnt = sum(1 for _, _, b in rows if b)
    b_disc = sum(1 for _, a, b in rows if a and not b)
    c_disc = sum(1 for _, a, b in rows if b and not a)
    p_mc = mcnemar_exact(b_disc, c_disc)
    diff_pct, ci_lo, ci_hi = cluster_bootstrap_diff(rows, n_boot=10000, seed=seed)
    return {
        "comparison": f"{method_a} vs {method_b}",
        "n_drugs": n,
        "gemini_pct": 100.0 * a_cnt / n,
        "other_pct": 100.0 * b_cnt / n,
        "b_gemini_only": b_disc,
        "c_other_only": c_disc,
        "p_mcnemar": p_mc,
        "diff_pct": diff_pct,
        "ci_low": ci_lo,
        "ci_high": ci_hi,
    }


def _finalize_comparisons(items: list[dict]) -> list[dict]:
    if not items:
        return []
    adj = holm([it["p_mcnemar"] for it in items])
    out = []
    for it, ph in zip(items, adj):
        row = dict(it)
        row["p_holm"] = ph
        excludes_zero = (row["ci_low"] > 0.0) or (row["ci_high"] < 0.0)
        row["decision"] = "better" if (ph < 0.05 and excludes_zero) else "no detectable difference"
        out.append(row)
    return out


PRIMARY_COLS = [
    "comparison", "n_drugs", "gemini_pct", "other_pct", "b_gemini_only", "c_other_only",
    "p_mcnemar", "p_holm", "diff_pct", "ci_low", "ci_high", "decision",
]


def build_primary(drug_records: list[dict], seed: int) -> pd.DataFrame:
    items = []
    for other in COMPARATORS:
        res = _paired_comparison(drug_records, "gemini", other, "raw", "mock_digital", seed=seed)
        if res is not None:
            items.append(res)
    return pd.DataFrame(_finalize_comparisons(items), columns=PRIMARY_COLS)


def build_secondary(drug_records: list[dict], seed: int) -> pd.DataFrame:
    """Pre-registered comparator (footnote): gemini vs tesseract_base on mock_digital raw stage."""
    res = _paired_comparison(drug_records, "gemini", "tesseract_base", "raw", "mock_digital", seed=seed)
    if res is None:
        return pd.DataFrame(columns=PRIMARY_COLS)
    rows = _finalize_comparisons([res])
    for row in rows:
        row["decision"] = f"{row['decision']} (pre-registered comparator; footnote)"
    return pd.DataFrame(rows, columns=PRIMARY_COLS)


def meal_none_to_blank(raw_by_method: dict) -> dict:
    """Return a deep copy of raw_by_method with drug['meal'] == 'none' replaced by None."""
    copied = copy.deepcopy(raw_by_method)
    for rec_map in copied.values():
        for rec in rec_map.values():
            for d in rec.get("drugs") or []:
                if d.get("meal") == "none":
                    d["meal"] = None
    return copied


def build_sensitivity(
    gt_by_img: dict, raw_by_method: dict, drug_records: list[dict], seed: int, pair_threshold: float = 50
) -> pd.DataFrame:
    cols = ["check"] + PRIMARY_COLS
    all_rows = []

    def add_check(name: str, recs: list[dict], gem_name: str = "gemini", stage: str = "raw", pred_fn=None):
        items = []
        for other in COMPARATORS:
            res = _paired_comparison(recs, gem_name, other, stage, "mock_digital", pred_fn=pred_fn, seed=seed)
            if res is not None:
                items.append(res)
        for row in _finalize_comparisons(items):
            row["check"] = name
            all_rows.append(row)

    add_check("no_three_meals", drug_records, pred_fn=lambda r: r["direction_type"] != "three_meals")
    multi_imgs = {img for img, gts in gt_by_img.items() if len(gts) > 1}
    add_check("single_drug_only", drug_records, pred_fn=lambda r: r["image"] not in multi_imgs)
    add_check("checked_stage", drug_records, stage="checked")

    for thresh in (40, 60):
        _, recs_t, _ = evaluate_dataset(gt_by_img, raw_by_method, pair_threshold=thresh)
        add_check(f"pair_threshold_{thresh}", recs_t)

    raw_none_blank = meal_none_to_blank(raw_by_method)
    _, recs_none_blank, _ = evaluate_dataset(gt_by_img, raw_none_blank, pair_threshold=pair_threshold)
    add_check("meal_none_as_blank", recs_none_blank)

    for tag in ("gemini_r2", "gemini_r3"):
        if tag in raw_by_method and raw_by_method[tag]:
            add_check(tag, drug_records, gem_name=tag)

    return pd.DataFrame(all_rows, columns=cols)


def build_consistency(drug_records: list[dict]) -> pd.DataFrame:
    cols = [
        "source", "n_images", "n_gt_drugs", "n_all3_paired",
        "consistent_pct", "consistent_low", "consistent_high",
        "r1_fully_correct_pct", "r2_fully_correct_pct", "r3_fully_correct_pct",
    ]
    by_run = {}
    for m in ("gemini", "gemini_r2", "gemini_r3"):
        by_run[m] = {(r["image"], r["drug_no"]): r for r in drug_records if r["method"] == m and r["stage"] == "raw"}
    common_keys = sorted(set(by_run["gemini"]) & set(by_run["gemini_r2"]) & set(by_run["gemini_r3"]))
    if not common_keys:
        return pd.DataFrame(columns=cols)

    def sig(pred_dict):
        return (
            names.normalize(pred_dict.get("name", "")),
            pred_dict.get("pills_per_dose"),
            tuple(sorted(pred_dict.get("slots") or ())),
            pred_dict.get("meal"),
        )

    rows = []
    avail = [s for s in SOURCES if any(by_run["gemini"][k]["source"] == s for k in common_keys)]
    for src in avail + ["all"]:
        keys = common_keys if src == "all" else [k for k in common_keys if by_run["gemini"][k]["source"] == src]
        imgs = {k[0] for k in keys}
        all3 = [k for k in keys if all(by_run[m][k]["paired"] for m in ("gemini", "gemini_r2", "gemini_r3"))]
        same = sum(1 for k in all3 if sig(by_run["gemini"][k]["pred"]) == sig(by_run["gemini_r2"][k]["pred"]) == sig(by_run["gemini_r3"][k]["pred"]))
        pct, lo, hi = wilson(same, len(all3))
        rows.append({
            "source": src,
            "n_images": len(imgs),
            "n_gt_drugs": len(keys),
            "n_all3_paired": len(all3),
            "consistent_pct": pct,
            "consistent_low": lo,
            "consistent_high": hi,
            "r1_fully_correct_pct": 100.0 * sum(1 for k in keys if by_run["gemini"][k]["fully_correct"]) / len(keys),
            "r2_fully_correct_pct": 100.0 * sum(1 for k in keys if by_run["gemini_r2"][k]["fully_correct"]) / len(keys),
            "r3_fully_correct_pct": 100.0 * sum(1 for k in keys if by_run["gemini_r3"][k]["fully_correct"]) / len(keys),
        })
    return pd.DataFrame(rows, columns=cols)


def build_cost(gt_by_img: dict, gem_map: dict) -> pd.DataFrame:
    cols = [
        "source", "n_images",
        "prompt_mean", "prompt_median",
        "output_mean", "output_median",
        "thoughts_mean", "thoughts_median",
        "total_mean", "total_median",
    ]
    by_src = defaultdict(list)
    for image, gts in gt_by_img.items():
        if image not in gem_map:
            continue
        usage = gem_map[image].get("usage")
        if usage:
            by_src[gts[0]["source"]].append(usage)

    def stats_pair(vals):
        clean = [v for v in vals if v is not None]
        if not clean:
            return (math.nan, math.nan)
        return (float(np.mean(clean)), float(np.median(clean)))

    rows = []
    avail = [s for s in SOURCES if by_src[s]]
    for src in avail + (["all"] if avail else []):
        usages = [u for s in avail for u in by_src[s]] if src == "all" else by_src[src]
        pm, pmed = stats_pair([u.get("prompt_token_count") for u in usages])
        om, omed = stats_pair([u.get("candidates_token_count") for u in usages])
        tm, tmed = stats_pair([u.get("thoughts_token_count") for u in usages])
        totm, totmed = stats_pair([u.get("total_token_count") for u in usages])
        rows.append({
            "source": src,
            "n_images": len(usages),
            "prompt_mean": pm,
            "prompt_median": pmed,
            "output_mean": om,
            "output_median": omed,
            "thoughts_mean": tm,
            "thoughts_median": tmed,
            "total_mean": totm,
            "total_median": totmed,
        })
    return pd.DataFrame(rows, columns=cols)


def build_consensus_audit(drug_records: list[dict]) -> pd.DataFrame:
    """List every (image, drug, field) where all >=2 pairing methods agree on the same wrong non-null value."""
    cols = ["image", "source", "label_id", "drug_no", "field", "gt_value", "agreed_pred", "methods"]
    by_drug = defaultdict(dict)
    for r in drug_records:
        if r["stage"] == "raw" and r["method"] in MAIN_METHODS and r["paired"]:
            by_drug[(r["image"], r["drug_no"])][r["method"]] = r

    rows = []
    for (image, dno), m_map in sorted(by_drug.items()):
        if len(m_map) < 2:
            continue
        sample = next(iter(m_map.values()))
        gt = sample["gt"]
        for field in FIELDS:
            if any(r["outcomes"][field] != "wrong" for r in m_map.values()):
                continue
            vals = []
            for r in m_map.values():
                p = r["pred"]
                if field == "name":
                    vals.append(names.normalize(p.get("name", "")))
                elif field == "slots":
                    vals.append(tuple(sorted(p.get("slots") or ())))
                else:
                    vals.append(p.get(field))
            if any(v is None or v == "" or v == () for v in vals):
                continue
            if len(set(vals)) == 1:
                agreed = ";".join(vals[0]) if field == "slots" else str(vals[0])
                rows.append({
                    "image": image,
                    "source": sample["source"],
                    "label_id": sample["label_id"],
                    "drug_no": dno,
                    "field": field,
                    "gt_value": _fmt_gt_val(field, gt),
                    "agreed_pred": agreed,
                    "methods": ";".join(sorted(m_map.keys())),
                })
    return pd.DataFrame(rows, columns=cols)


def main():
    parser = argparse.ArgumentParser(description="Score saved evaluation results and emit CSV tables.")
    parser.add_argument("--source", type=str, default=None, help="Filter by ground_truth source")
    parser.add_argument("--labels", type=str, default=None, help="Comma-separated label_ids")
    args = parser.parse_args()

    config = setup()
    pair_threshold = config["pair_threshold"]
    text_threshold = config["text_found_threshold"]
    seed = config["seed"]

    gt_by_img = load_ground_truth(args.source, args.labels)
    img_set = set(gt_by_img.keys())
    raw_by_method = {m: load_raw_results(m, img_set) for m in ALL_METHODS}
    raw_by_method = {m: v for m, v in raw_by_method.items() if v}
    tess_text_raw = load_raw_results("tesseract", img_set)  # OCR text only (deviation #28)

    per_field_rows, drug_records, image_records = evaluate_dataset(gt_by_img, raw_by_method, pair_threshold)

    RESULTS.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(per_field_rows).to_csv(RESULTS / "per_field.csv", index=False, encoding="utf-8")
    build_summary(drug_records, image_records).to_csv(RESULTS / "summary.csv", index=False, encoding="utf-8")
    build_text_level(gt_by_img, tess_text_raw, drug_records, text_threshold).to_csv(
        RESULTS / "text_level.csv", index=False, encoding="utf-8"
    )
    build_breakdown(drug_records).to_csv(RESULTS / "breakdown.csv", index=False, encoding="utf-8")
    build_digital_vs_photo(drug_records).to_csv(RESULTS / "digital_vs_photo.csv", index=False, encoding="utf-8")
    build_time(gt_by_img, raw_by_method).to_csv(RESULTS / "time.csv", index=False, encoding="utf-8")
    build_primary(drug_records, seed).to_csv(RESULTS / "primary.csv", index=False, encoding="utf-8")
    build_secondary(drug_records, seed).to_csv(RESULTS / "secondary.csv", index=False, encoding="utf-8")
    build_sensitivity(gt_by_img, raw_by_method, drug_records, seed, pair_threshold).to_csv(
        RESULTS / "sensitivity.csv", index=False, encoding="utf-8"
    )
    build_consistency(drug_records).to_csv(RESULTS / "consistency.csv", index=False, encoding="utf-8")
    build_cost(gt_by_img, raw_by_method.get("gemini", {})).to_csv(RESULTS / "cost.csv", index=False, encoding="utf-8")
    build_consensus_audit(drug_records).to_csv(RESULTS / "consensus_audit.csv", index=False, encoding="utf-8")

    print(f"Scored {len(gt_by_img)} image(s) across methods={list(raw_by_method.keys())}; wrote 12 CSVs to {RESULTS}")


if __name__ == "__main__":
    main()
