Archived 2026-12-14: the photo protocol (printing W1–W6) was not used; the rules live in docs/GROUND_TRUTH_RULES.md

# Annotation & Photo Protocol Guide

## 1. Ground-Truth Rules ("Only What Is Printed")

Ground truth records **only what is explicitly printed** on the medicine bag, matching the safety principle in `Sam_Function1_LINE_Bot/f1_prepare/vlm.py` (never guess unprinted medical values):

1. **Unprinted fields are blank** (`""`, meaning the model should return `null`).
2. **Pure daily frequencies stay blank for `slots`**: phrases like `BID`, `TID`, `每日三次`, or `一天兩次` without specific times of day give blank `slots`.
3. **Lenient meal-anchored slot rule** (project decision for meal-named times):
   - `每日三餐`, `三餐飯後`, `3餐` → `morning;noon;evening`.
   - `早餐` / `早飯` → `morning`; `午餐` / `中餐` → `noon`; `晚餐` / `晚飯` → `evening`.
4. **Fractions give blank `pills_per_dose`**: values such as `半顆`, `半粒`, `1/2`, or `0.5` are recorded as blank `""`.
5. **Ticked pictogram boxes count as printed** (formats F5, F7, and W7): any ticked box among `早上`, `中午`, `晚上`, `睡前`, `飯前`, `飯後` is part of the printed ground truth.
6. **Unticked boxes are not instructions**: the F4 clinic panel prints options such as `□一日3次` with no tick; they never enter the ground truth.

### Examples

| Printed text / markings | `pills_per_dose` | `slots` | `meal` |
|---|---|---|---|
| `1# TID PC` | `1` | *(blank)* | `after` |
| `每日三餐飯後 每次一粒` | `1` | `morning;noon;evening` | `after` |
| `白：一天三次飯前` | *(blank — depends on dose col)* | *(blank)* | `before` |
| `每次 0.5 顆` | *(blank)* | *(depends on timing)* | *(depends on timing)* |
| F5/F7 with only `每次 1 顆` printed and `早上` + `飯後` boxes ticked | `1` | `morning` | `after` |

---

## 2. Photo Collection Protocol (Step 7)

### Printing & W7 setup
1. Print `experiments/data/mock_labels/print_A4.pdf` (72 pages) at **100% scale ("actual size")** and cut the labels apart.
2. Print the 6 web samples from `experiments/data/web_candidates/`:
   - **W1**: `vghtpe_drug_bag_guide.pdf` page 2
   - **W2**: `tfda/tfda_education.pdf` page 13
   - **W3**: `jah/jah_bag_examples_101_clean.pdf` page 2
   - **W4**: `jah/jah_bag_examples_101_clean.pdf` page 4
   - **W5**: `tonyen/tyh_security001.pdf` page 1 (front of the bag only)
   - **W6**: `cth/W6_cardinal_tien_celebrex.jpg`
3. Do **not** reprint **W7**. Copy `experiments/data/web_candidates/user_photo/W7_anxin_voren.png` to `experiments/data/photos/W7__original.png` unchanged.

### Camera & File Naming
- Turn **off** location tagging in the phone camera.
- Use the rear camera with default settings.
- Name every photo `<id>__<condition>.jpg` (e.g. `F3_07__tilted.jpg`, `G05__clear.jpg`, `W3__clear.jpg`) and place it in `experiments/data/photos/`.

### What to Photograph
1. **84 mock photos** (`F1_01`–`F7_12`): take one photo of each mock label under its assigned condition, with the label filling at least **60%** of the frame.
   - Label *j* (1–12) of every format uses:
     `["clear", "tilted", "low_light", "glare", "creased", "blurry"][(j - 1) % 6]`
   - **Important:** Take the `creased` photos **last**, because group photos reuse the same printed labels.
2. **12 group photos** (`G01`–`G12`): take one `clear` photo per row of `experiments/data/mock_labels/groups.csv`. Lay the listed labels side by side, upright, not overlapping, all fully in the frame, filling the frame as much as possible.
3. **12 printed web photos** (`W1`–`W6`): take two photos of each printed web sample — one `clear` and one `tilted`.

### Condition Definitions

| Condition | How to take the photo |
|---|---|
| `clear` | Flat, daylight, straight above |
| `tilted` | About 30° angle |
| `low_light` | Room lights off, one dim lamp |
| `glare` | Desk lamp reflecting on the paper |
| `creased` | Crumple the paper, then flatten it |
| `blurry` | Deliberately slightly out of focus or with slight hand motion |

### After Taking Photos
Run from the repository root:
```powershell
Sam_Function1_LINE_Bot\.venv\Scripts\python.exe experiments\build_ground_truth.py
Sam_Function1_LINE_Bot\.venv\Scripts\python.exe experiments\check_ground_truth.py
```
Expected total: **193 images** (84 `mock_digital`, 84 `mock_photo`, 12 `group_photo`, 13 `web_photo`).
