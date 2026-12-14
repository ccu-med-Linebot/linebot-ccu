"""Offline combined method mirroring vlm.extract_drugs lines 210-230 from saved Gemini JSONs."""
import argparse
import csv
import json
import time
from datetime import datetime

from common import DATA, ROOT, setup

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
    parser = argparse.ArgumentParser(description="Run offline combined Gemini+OCR method.")
    parser.add_argument("--source", type=str, default=None, help="Filter by ground_truth source")
    parser.add_argument("--labels", type=str, default=None, help="Comma-separated label_ids")
    args = parser.parse_args()

    setup()
    from f1_prepare import ocr_fallback, supplement, vlm

    keep = allowed_images(args.source, args.labels)
    gem_dir = RESULTS / "raw" / "gemini"
    comb_dir = RESULTS / "raw" / "combined"
    comb_dir.mkdir(parents=True, exist_ok=True)

    for gem_path in sorted(gem_dir.glob("*.json")):
        gem = json.loads(gem_path.read_text(encoding="utf-8"))
        image = gem["image"]
        if keep is not None and image not in keep:
            continue

        out_path = comb_dir / gem_path.name
        if out_path.exists():
            print(f"skipped combined {image}")
            continue

        started_at = datetime.now().astimezone().isoformat(timespec="seconds")
        drugs = [vlm.ReaderDrug.model_validate(d) for d in gem.get("drugs", [])]
        img_bytes = (DATA / image).read_bytes()

        can_fill = bool(
            gem.get("ok")
            and drugs
            and all(
                d.name.strip()
                and "name" not in getattr(d, "reader_flags", [])
                and (d.pills_per_dose is None or d.pills_per_dose >= 1)
                for d in drugs
            )
        )

        t0 = time.perf_counter()
        ok = True
        err_type = None
        err_msg = None
        out_drugs = []

        if can_fill:
            step_path = "fill_gaps"
            out_drugs = [d.model_dump() for d in supplement.fill_gaps(drugs, img_bytes)]
        else:
            step_path = "ocr_fallback"
            try:
                out_drugs = [d.model_dump() for d in ocr_fallback.read_ocr(img_bytes)]
            except ocr_fallback.LayoutReview as e:
                ok = False
                err_type = "LayoutReview"
                err_msg = str(e)
            except vlm.VLMError as e:
                ok = False
                err_type = "OCRFailed"
                err_msg = str(e)
            except ValueError as e:
                ok = False
                err_type = type(e).__name__
                err_msg = str(e)

        step_seconds = time.perf_counter() - t0
        gem_seconds = gem["seconds"][0] if gem.get("seconds") else 0.0

        payload = {
            "image": image,
            "method": "combined",
            "model": gem.get("model"),
            "started_at": started_at,
            "ok": ok,
            "error_type": err_type,
            "error_message": err_msg,
            "seconds": [gem_seconds + step_seconds],
            "path": step_path,
            "drugs": out_drugs,
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote combined {image} path={step_path} ok={ok} ({gem_seconds + step_seconds:.2f}s)")


if __name__ == "__main__":
    main()
