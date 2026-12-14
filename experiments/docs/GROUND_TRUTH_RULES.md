# Ground-Truth Rules

*(Copied verbatim from Section 1 of `archive/ANNOTATION_GUIDE.md`.)*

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
