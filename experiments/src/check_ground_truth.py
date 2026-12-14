"""Validate experiments/data/ground_truth.csv against all schema and disk-presence checks."""
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

from common import DATA

EXPECTED_COLS = [
    "image", "source", "label_id", "drug_no", "name_zh", "name_en",
    "pills_per_dose", "slots", "meal", "format", "direction_type", "time_style", "condition",
]
SOURCES = {"mock_digital", "mock_photo", "group_photo", "web_photo"}
CONDS = ["clear", "tilted", "low_light", "glare", "creased", "blurry"]
CONDITIONS = {"digital", "original", *CONDS}
FORMATS = {"F1", "F2", "F3", "F4", "F5", "F6", "F7", "web"}
DIRECTION_TYPES = {"explicit", "three_meals", "freq_only", "half", "prn", "no_meal", "web"}
TIME_STYLES = {"both", "symbols", "text", ""}
MEALS = {"before", "after", ""}
SLOTS = {"morning", "noon", "evening", "bedtime"}


def check_expected_condition(idx, row):
    """Return an error string if row's condition violates its source/label_id assignment."""
    src, lid, cond = row["source"], row["label_id"], row["condition"]
    if src == "mock_photo":
        if not lid[-2:].isdigit():
            return f"Line {idx}: invalid mock_photo label_id '{lid}'"
        # Printed-label photos may be plain 'clear' shots (print batch) or the label's assigned condition.
        expected = CONDS[(int(lid[-2:]) - 1) % 6]
        if cond not in ("clear", expected):
            return f"Line {idx}: {lid} has condition '{cond}', expected 'clear' or '{expected}'"
    elif src == "group_photo":
        if cond != "clear":
            return f"Line {idx}: group_photo {lid} has condition '{cond}', expected 'clear'"
    elif src == "web_photo":
        if lid == "W7":
            if cond != "original":
                return f"Line {idx}: W7 has condition '{cond}', expected 'original'"
        elif cond not in ("clear", "tilted"):
            return f"Line {idx}: web_photo {lid} has condition '{cond}', expected 'clear' or 'tilted'"
    elif src == "mock_digital":
        if cond != "digital":
            return f"Line {idx}: mock_digital {lid} has condition '{cond}', expected 'digital'"
    return None


def main():
    gt_path = DATA / "ground_truth.csv"
    if not gt_path.is_file():
        print(f"ERROR: {gt_path} does not exist.")
        sys.exit(1)

    errors = []
    with gt_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        missing = [c for c in EXPECTED_COLS if c not in cols]
        extra = [c for c in cols if c not in EXPECTED_COLS]
        if missing:
            errors.append(f"Missing columns: {missing}")
        if extra:
            errors.append(f"Extra columns: {extra}")
        if cols != EXPECTED_COLS and not missing and not extra:
            errors.append(f"Unexpected column order: {cols}")

        if missing:
            for e in errors:
                print(f"ERROR: {e}")
            sys.exit(1)

        seen_pairs = set()
        img_sources = {}
        photo_files = defaultdict(set)
        row_count = 0

        for idx, row in enumerate(reader, start=2):
            row_count += 1
            if row["source"] not in SOURCES:
                errors.append(f"Line {idx}: invalid source '{row['source']}'")
            if row["condition"] not in CONDITIONS:
                errors.append(f"Line {idx}: invalid condition '{row['condition']}'")
            cond_err = check_expected_condition(idx, row)
            if cond_err:
                errors.append(cond_err)
            if row["format"] not in FORMATS:
                errors.append(f"Line {idx}: invalid format '{row['format']}'")
            if row["direction_type"] not in DIRECTION_TYPES:
                errors.append(f"Line {idx}: invalid direction_type '{row['direction_type']}'")
            if row["time_style"] not in TIME_STYLES:
                errors.append(f"Line {idx}: invalid time_style '{row['time_style']}'")
            if row["meal"] not in MEALS:
                errors.append(f"Line {idx}: invalid meal '{row['meal']}'")

            if row["slots"]:
                tokens = row["slots"].split(";")
                if any(t not in SLOTS for t in tokens) or len(set(tokens)) != len(tokens):
                    errors.append(f"Line {idx}: invalid slots '{row['slots']}'")

            pills = row["pills_per_dose"]
            if pills != "":
                if not pills.isdigit() or int(pills) < 1:
                    errors.append(f"Line {idx}: invalid pills_per_dose '{pills}'")

            dno = row["drug_no"]
            if not dno.isdigit() or int(dno) < 1:
                errors.append(f"Line {idx}: invalid drug_no '{dno}'")

            if not row["name_zh"].strip() and not row["name_en"].strip():
                errors.append(f"Line {idx}: both name_zh and name_en are empty")

            img_rel = row["image"]
            img_path = Path(img_rel)
            if img_path.parts and img_path.parts[0] == "photos":
                photo_id = img_path.stem.split("__")[0]
                photo_files[(photo_id, row["condition"])].add(img_rel)

            if not (DATA / img_rel).is_file():
                errors.append(f"Line {idx}: image missing on disk: '{img_rel}'")

            pair = (img_rel, dno)
            if pair in seen_pairs:
                errors.append(f"Line {idx}: duplicate (image, drug_no) pair {pair}")
            seen_pairs.add(pair)
            img_sources[img_rel] = row["source"]

    for (photo_id, cond), files in sorted(photo_files.items()):
        if len(files) > 1:
            errors.append(f"Duplicate photo for ({photo_id}, {cond}): {sorted(files)}")

    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        sys.exit(1)

    counts = Counter(img_sources.values())
    print(f"OK: {len(img_sources)} images ({dict(counts)}), {row_count} rows.")


if __name__ == "__main__":
    main()
