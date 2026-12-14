"""Evaluate tesseract_base and tesseract_tuned on fresh_labels without reusing test drugs."""
import csv
import json
from collections import defaultdict
from datetime import datetime

import pandas as pd

from common import DATA, ROOT, setup
from run_baseline import parse_baseline
from run_eval import ocr_text, tesseract_executable, tesseract_version
from tuned_rules import parse_tuned
import score

RESULTS = ROOT / "experiments" / "results"


def load_fresh_gt() -> dict[str, list[dict]]:
    """Build ground-truth dict keyed by image for data/fresh_labels/mock_ground_truth.csv."""
    fresh_csv = DATA / "fresh_labels" / "mock_ground_truth.csv"
    by_img = defaultdict(list)
    with fresh_csv.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            image = f"fresh_labels/{r['label_id']}.png"
            by_img[image].append({
                "image": image,
                "source": "mock_fresh",
                "label_id": r["label_id"],
                "drug_no": r["drug_no"],
                "name_zh": r["name_zh"],
                "name_en": r["name_en"],
                "pills_per_dose": r["pills_per_dose"],
                "slots": r["slots"],
                "meal": r["meal"],
                "format": r["format"],
                "direction_type": r["direction_type"],
                "time_style": r["time_style"],
                "condition": "digital",
            })
    return dict(by_img)


def main():
    config = setup()
    pair_threshold = config["pair_threshold"]
    tess_ver = tesseract_version(tesseract_executable())

    fresh_gt = load_fresh_gt()
    test_gt = score.load_ground_truth("mock_digital")

    fresh_names = {r["name_en"] for rows in fresh_gt.values() for r in rows if r["name_en"]}
    test_names = {r["name_en"] for rows in test_gt.values() for r in rows if r["name_en"]}
    overlap = len(fresh_names & test_names)
    print(f"Fresh labels: {len(fresh_gt)} images, name_en overlap with test set: {overlap}")

    raw_dir = RESULTS / "raw" / "fresh_tesseract"
    raw_dir.mkdir(parents=True, exist_ok=True)

    fresh_tess = {}
    for image in sorted(fresh_gt.keys()):
        out_path = raw_dir / (image.replace("/", "__") + ".json")
        if out_path.exists():
            rec = json.loads(out_path.read_text(encoding="utf-8"))
        else:
            img_bytes = (DATA / image).read_bytes()
            txt = ocr_text(img_bytes)
            rec = {
                "image": image,
                "method": "fresh_tesseract",
                "model": tess_ver,
                "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "ok": txt is not None,
                "ocr_text": txt,
            }
            out_path.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        fresh_tess[image] = rec

    fresh_parsed = {"tesseract_base": {}, "tesseract_tuned": {}}
    for image, rec in fresh_tess.items():
        txt = rec.get("ocr_text")
        fresh_parsed["tesseract_base"][image] = {
            "image": image,
            "ok": True,
            "drugs": [d.model_dump() for d in parse_baseline(txt)],
        }
        fresh_parsed["tesseract_tuned"][image] = {
            "image": image,
            "ok": True,
            "drugs": [d.model_dump() for d in parse_tuned(txt)],
        }

    _, fresh_dr, fresh_ir = score.evaluate_dataset(fresh_gt, fresh_parsed, pair_threshold)
    fresh_sum = score.build_summary(fresh_dr, fresh_ir)

    test_parsed = {
        m: score.load_raw_results(m, set(test_gt.keys())) for m in ("tesseract_base", "tesseract_tuned")
    }
    _, test_dr, test_ir = score.evaluate_dataset(test_gt, test_parsed, pair_threshold)
    test_sum = score.build_summary(test_dr, test_ir)

    out_rows = []
    for method in ("tesseract_base", "tesseract_tuned"):
        # score.build_summary only emits per-source rows for score.SOURCES,
        # so since fresh_gt contains only fresh images, "all" is the fresh set.
        f_row = fresh_sum[(fresh_sum["method"] == method) & (fresh_sum["stage"] == "raw") & (fresh_sum["source"] == "all")].iloc[0]
        t_row = test_sum[(test_sum["method"] == method) & (test_sum["stage"] == "raw") & (test_sum["source"] == "mock_digital")].iloc[0]
        out_rows.append({
            "method": method,
            "fresh_n_images": int(f_row["n_images"]),
            "fresh_n_drugs": int(f_row["n_gt_drugs"]),
            "fresh_fully_correct_pct": f_row["drug_fully_correct_pct"],
            "fresh_fully_correct_low": f_row["drug_fully_correct_low"],
            "fresh_fully_correct_high": f_row["drug_fully_correct_high"],
            "fresh_name_correct_pct": f_row["name_correct_pct"],
            "fresh_pills_correct_pct": f_row["pills_per_dose_correct_pct"],
            "fresh_slots_correct_pct": f_row["slots_correct_pct"],
            "fresh_meal_correct_pct": f_row["meal_correct_pct"],
            "test_n_images": int(t_row["n_images"]),
            "test_n_drugs": int(t_row["n_gt_drugs"]),
            "test_fully_correct_pct": t_row["drug_fully_correct_pct"],
            "test_fully_correct_low": t_row["drug_fully_correct_low"],
            "test_fully_correct_high": t_row["drug_fully_correct_high"],
            "test_name_correct_pct": t_row["name_correct_pct"],
            "test_pills_correct_pct": t_row["pills_per_dose_correct_pct"],
            "test_slots_correct_pct": t_row["slots_correct_pct"],
            "test_meal_correct_pct": t_row["meal_correct_pct"],
            "name_en_overlap": overlap,
        })

    out_csv = RESULTS / "fresh_check.csv"
    pd.DataFrame(out_rows).to_csv(out_csv, index=False, encoding="utf-8")
    print(f"Wrote {out_csv}")


if __name__ == "__main__":
    main()
