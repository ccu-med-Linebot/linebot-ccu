"""Build experiments/data/ground_truth.csv from mock_labels, photos, groups, and web ground truth."""
import csv
import re
from collections import Counter, defaultdict

from common import DATA

GT_COLS = [
    "image", "source", "label_id", "drug_no", "name_zh", "name_en",
    "pills_per_dose", "slots", "meal", "format", "direction_type", "time_style", "condition",
]
PHOTO_EXTS = {".jpg", ".jpeg", ".png"}
PHOTO_CONDITIONS = {"clear", "tilted", "low_light", "glare", "creased", "blurry", "original"}
MOCK_ID_RE = re.compile(r"^F[1-7]_\d\d$")
GROUP_ID_RE = re.compile(r"^G\d\d$")
WEB_ID_RE = re.compile(r"^W\d$")


def load_rows_by_id(csv_path):
    """Group CSV rows by label_id while preserving file order."""
    grouped = defaultdict(list)
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            grouped[row["label_id"]].append(row)
    return grouped


def load_groups(csv_path):
    """Return mapping group_id -> list of member label_ids."""
    groups = {}
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            groups[row["group_id"]] = row["label_ids"].split(";")
    return groups


def make_row(image, source, base, condition, drug_no=None, fmt=None, direction_type=None, time_style=None):
    return {
        "image": image,
        "source": source,
        "label_id": base["label_id"],
        "drug_no": str(drug_no) if drug_no is not None else base["drug_no"],
        "name_zh": base["name_zh"],
        "name_en": base["name_en"],
        "pills_per_dose": base["pills_per_dose"],
        "slots": base["slots"],
        "meal": base["meal"],
        "format": fmt if fmt is not None else base["format"],
        "direction_type": direction_type if direction_type is not None else base["direction_type"],
        "time_style": time_style if time_style is not None else base["time_style"],
        "condition": condition,
    }


def main():
    mock_dir = DATA / "mock_labels"
    photos_dir = DATA / "photos"
    web_csv = DATA / "web_candidates" / "web_ground_truth.csv"

    mock_gt = load_rows_by_id(mock_dir / "mock_ground_truth.csv")
    groups = load_groups(mock_dir / "groups.csv")
    web_gt = load_rows_by_id(web_csv)

    out_rows = []

    # 1. Digital mock labels
    for p in sorted(mock_dir.iterdir()):
        if p.is_file() and p.suffix.lower() == ".png" and MOCK_ID_RE.match(p.stem):
            if p.stem not in mock_gt:
                print(f"WARNING: digital label {p.name} missing from mock_ground_truth.csv, skipping.")
                continue
            rel = f"mock_labels/{p.name}"
            for r in mock_gt[p.stem]:
                out_rows.append(make_row(rel, "mock_digital", r, "digital"))

    # 2. Photos in data/photos/
    if photos_dir.exists():
        for p in sorted(photos_dir.iterdir()):
            if not p.is_file() or p.suffix.lower() not in PHOTO_EXTS:
                continue
            parts = p.stem.split("__")
            if len(parts) != 2:
                print(f"WARNING: skipping {p.name} (expected <id>__<condition>).")
                continue
            photo_id, condition = parts
            if condition not in PHOTO_CONDITIONS:
                print(f"WARNING: skipping {p.name} (unknown condition '{condition}').")
                continue

            rel = f"photos/{p.name}"
            if MOCK_ID_RE.match(photo_id) and photo_id in mock_gt:
                for r in mock_gt[photo_id]:
                    out_rows.append(make_row(rel, "mock_photo", r, condition))
            elif GROUP_ID_RE.match(photo_id) and photo_id in groups:
                drug_no = 1
                for member_id in groups[photo_id]:
                    for r in mock_gt[member_id]:
                        out_rows.append(make_row(rel, "group_photo", r, condition, drug_no=drug_no))
                        drug_no += 1
            elif WEB_ID_RE.match(photo_id) and photo_id in web_gt:
                for r in web_gt[photo_id]:
                    out_rows.append(
                        make_row(rel, "web_photo", r, condition, fmt="web", direction_type="web", time_style="")
                    )
            else:
                print(f"WARNING: skipping {p.name} (unknown id '{photo_id}').")

    out_path = DATA / "ground_truth.csv"
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=GT_COLS)
        writer.writeheader()
        writer.writerows(out_rows)

    by_src = Counter()
    seen_imgs = set()
    for r in out_rows:
        if r["image"] not in seen_imgs:
            seen_imgs.add(r["image"])
            by_src[r["source"]] += 1
    print(f"Wrote {len(out_rows)} rows across {len(seen_imgs)} images to {out_path}: {dict(by_src)}")


if __name__ == "__main__":
    main()
