"""Layout-free OCR baseline (`tesseract_base`) computed offline from saved Tesseract text."""
import argparse
import csv
import json
import re
import statistics
import sys
import time
import unicodedata
from datetime import datetime

from common import DATA, ROOT, SAM, setup

if str(SAM) not in sys.path:
    sys.path.insert(0, str(SAM))

from f1_prepare.ocr_fallback import NUMBER, SLOT_WORDS, chinese_number
from f1_prepare.vlm import ReaderDrug

RESULTS = ROOT / "experiments" / "results"
ANCHOR = re.compile(r"(?:藥\s*品\s*名\s*稱|藥\s*名|品\s*名|Drug\s*name|Medicine\s*name)\s*[:：]?\s*(.*)$", re.I)
PRODUCT = re.compile(r"(?i)TABLETS?|CAPSULES?|\bTAB\b|\bCAP\b|\d+(?:\.\d+)?\s*mg|錠|膠囊")
ENGLISH_LINE = re.compile(
    r"(\d+) tablets? per dose,? (once|twice|three times) daily,? (before|after) meals", re.I
)
SPLIT_WORDS_RE = re.compile(r"(?<=.)(?=每次|每日|飯前|飯後|餐前|餐後|睡前|中午|晚上|早上|必要時|需要時)")
DOSE_RE = re.compile(rf"(?:每次|一次)(?:服用|吃|口服)?({NUMBER})(?:錠|片|粒|顆)")


def parse_baseline(text: str | None) -> list[ReaderDrug]:
    """Extract ReaderDrug items from raw OCR text without layout rejection."""
    if not text:
        return []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    drug_starts = []
    for i, line in enumerate(lines):
        m = ANCHOR.search(line)
        if m:
            name = m.group(1).strip() or (lines[i + 1] if i + 1 < len(lines) else "")
            if drug_starts and i == drug_starts[-1][1] + 1:
                # Merge adjacent anchor lines into one drug, keeping the first line as block start.
                drug_starts[-1] = (drug_starts[-1][0], i, name)
            else:
                drug_starts.append((i, i, name))
    drug_starts = [(start_idx, name) for start_idx, _, name in drug_starts]

    if not drug_starts:
        for i, line in enumerate(lines):
            if PRODUCT.search(line):
                drug_starts.append((i, line))

    if not drug_starts:
        return []

    drugs = []
    for k, (start_idx, name) in enumerate(drug_starts):
        block_start = 0 if k == 0 else start_idx
        block_end = drug_starts[k + 1][0] if k + 1 < len(drug_starts) else len(lines)
        block = lines[block_start:block_end]

        doses, meals, slots = set(), set(), []
        for line in block:
            eng = ENGLISH_LINE.fullmatch(line)
            if eng:
                doses.add(int(eng[1]))
                meals.add(eng[3].lower())
                continue

            compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", line))
            compact = re.sub(r"^(?:用法用量|用法|服法):?", "", compact)
            compact = SPLIT_WORDS_RE.sub("，", compact)
            for word in re.split(r"[，,、;；。]+", compact):
                if not word:
                    continue
                dose = DOSE_RE.fullmatch(word)
                if dose:
                    val = chinese_number(dose[1])
                    if val is not None:
                        doses.add(val)
                elif word in ("飯前", "餐前", "飯後", "餐後"):
                    meals.add("before" if word.endswith("前") else "after")
                elif word in SLOT_WORDS:
                    slots.append(SLOT_WORDS[word])

        pills = next(iter(doses)) if len(doses) == 1 else None
        meal = next(iter(meals)) if len(meals) == 1 else None
        slot_list = list(dict.fromkeys(slots)) or None
        drugs.append(
            ReaderDrug(name=name, pills_per_dose=pills, slots=slot_list, meal=meal, color=None, shape=None)
        )
    return drugs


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
    parser = argparse.ArgumentParser(description="Run offline tesseract_base parser.")
    parser.add_argument("--source", type=str, default=None, help="Filter by ground_truth source")
    parser.add_argument("--labels", type=str, default=None, help="Comma-separated label_ids")
    parser.add_argument("--force", action="store_true", help="Overwrite existing tesseract_base JSONs")
    args = parser.parse_args()

    setup()
    keep = allowed_images(args.source, args.labels)
    tess_dir = RESULTS / "raw" / "tesseract"
    base_dir = RESULTS / "raw" / "tesseract_base"
    base_dir.mkdir(parents=True, exist_ok=True)

    for tess_path in sorted(tess_dir.glob("*.json")):
        tess = json.loads(tess_path.read_text(encoding="utf-8"))
        image = tess["image"]
        if keep is not None and image not in keep:
            continue

        out_path = base_dir / tess_path.name
        if out_path.exists() and not args.force:
            print(f"skipped tesseract_base {image}")
            continue

        started_at = datetime.now().astimezone().isoformat(timespec="seconds")
        t0 = time.perf_counter()
        drugs = parse_baseline(tess.get("ocr_text"))
        parse_seconds = time.perf_counter() - t0

        ocr_secs = tess.get("ocr_text_seconds") or tess.get("seconds") or [0.0]
        total_seconds = statistics.median(ocr_secs) + parse_seconds

        payload = {
            "image": image,
            "method": "tesseract_base",
            "model": tess.get("model"),
            "started_at": started_at,
            "ok": True,
            "error_type": None,
            "error_message": None,
            "seconds": [total_seconds],
            "drugs": [d.model_dump() for d in drugs],
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote tesseract_base {image} drugs={len(drugs)} ({total_seconds:.2f}s)")


if __name__ == "__main__":
    main()
