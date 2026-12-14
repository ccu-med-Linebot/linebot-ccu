"""Run tuned OCR rules (`tesseract_tuned`) offline from saved Tesseract text."""
import argparse
import csv
import json
import statistics
import time
from datetime import datetime

from common import DATA, ROOT, setup
from tuned_rules import parse_tuned

RESULTS = ROOT / "experiments" / "results"


def allowed_images(source_filter, labels_filter):
    """Return set of allowed image paths when --source or --labels is provided, else None."""
    if not source_filter and not labels_filter:
        return None
    wanted = {x.strip() for x in labels_filter.split(",") if x.strip()} if labels_filter else None
    rows = list(csv.DictReader((DATA / "ground_truth.csv").open("r", encoding="utf-8", newline="")))
    keep = set()
    for r in rows:
        if source_filter and r["source"] != source_filter:
            continue
        if wanted is not None and r["label_id"] not in wanted:
            continue
        keep.add(r["image"])
    return keep


def main():
    parser = argparse.ArgumentParser(description="Run offline tesseract_tuned parser.")
    parser.add_argument("--source", type=str, default=None, help="Filter by ground_truth source")
    parser.add_argument("--labels", type=str, default=None, help="Comma-separated label_ids")
    parser.add_argument("--force", action="store_true", help="Overwrite existing tesseract_tuned JSONs")
    args = parser.parse_args()

    setup()
    keep = allowed_images(args.source, args.labels)
    tess_dir = RESULTS / "raw" / "tesseract"
    tuned_dir = RESULTS / "raw" / "tesseract_tuned"
    tuned_dir.mkdir(parents=True, exist_ok=True)

    for tess_path in sorted(tess_dir.glob("*.json")):
        tess = json.loads(tess_path.read_text(encoding="utf-8"))
        image = tess["image"]
        if keep is not None and image not in keep:
            continue

        out_path = tuned_dir / tess_path.name
        if out_path.exists() and not args.force:
            print(f"skipped tesseract_tuned {image}")
            continue

        started_at = datetime.now().astimezone().isoformat(timespec="seconds")
        t0 = time.perf_counter()
        drugs = parse_tuned(tess.get("ocr_text"))
        parse_seconds = time.perf_counter() - t0

        ocr_secs = tess.get("ocr_text_seconds") or tess.get("seconds") or [0.0]
        total_seconds = statistics.median(ocr_secs) + parse_seconds

        payload = {
            "image": image,
            "method": "tesseract_tuned",
            "model": tess.get("model"),
            "started_at": started_at,
            "ok": True,
            "error_type": None,
            "error_message": None,
            "seconds": [total_seconds],
            "drugs": [d.model_dump() for d in drugs],
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote tesseract_tuned {image} drugs={len(drugs)} ({total_seconds:.2f}s)")


if __name__ == "__main__":
    main()
