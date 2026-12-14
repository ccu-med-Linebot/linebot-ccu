# Decisions log

Dated record of design decisions for the Gemini vs Tesseract evaluation. Newest first.

## 2026-12-14: after the freeze

| # | Decision | Reason |
|---|---|---|
| 28 | **Drop the `tesseract` method (Tesseract + Sam's layout parser) from scoring and reporting.** The primary test becomes one comparison: `gemini` vs `tesseract_base`, now simply called "Tesseract". The runner is unchanged (it still produces the OCR text the baseline needs); `combined` still uses Sam's parser, as the app does. Changed: `score.py` (`MAIN_METHODS`, `ALL_METHODS`, `COMPARATORS`, text-level input). User decision, logged as a post-freeze deviation | In the pilot, Sam's parser rejected all 7 layouts before reading any drug (even with the mock label ID removed), so it measures layout coverage, not OCR. It adds no information to an "LLM vs traditional OCR" comparison |
| 29 | The runner stops calling Sam's parser (`read_ocr`); it keeps only Tesseract's raw OCR text, timed 3×. `combined` is kept and still uses the parser through `run_combined.py`, as in the app | The parser is no longer scored (#28); it was about 2/3 of the run time |
| 30 | Add `tesseract_tuned`: the baseline rules extended in 5 general categories (normalisation, dose phrases, time words, meal words, drug finding), **tuned on the OCR text of the 84 digital test labels**, at most 3 rounds, each logged. Reported as a **secondary, optimistic** result ("Tesseract tuned on test labels"); the primary comparison stays Gemini vs the pre-registered `tesseract_base`. Photos and W7 are not used for tuning | User decision. Tuning on test labels inflates the score (a reviewer will note this), so the untuned result stays primary and the tuned one is labelled as a best case for rule-based OCR |
| 31 | **Fresh-label check:** after the tuned rules are frozen, generate 84 new labels (seed 2027, same 7 formats and same direction-type quota, **no drug shared with the test set**) and run both Tesseract rule sets on them once (Tesseract only, no Gemini). Report the fresh score next to the test score | Shows whether the tuning generalises to new drugs and doses within the same formats, or memorised the test labels. 12 per format instead of 4, because 4 per format would skip the half-pill and as-needed types |
| 32 | **Consensus audit (2026-12-14, user decisions).** 7 cases reviewed: 5 audit rows and 2 extra strict name gradings.<br>• **Correct answer kept (no change), 4 cases:**<br>&nbsp;&nbsp;◦ F4_07 d4 and F4_09 d4: label 一天一次飯前 prints no time, Gemini invented "morning";<br>&nbsp;&nbsp;◦ F4_03 d3 and F7_06 d1: meal "none", already covered by #25.<br>• **Gemini counted correct in the after-audit figure:**<br>&nbsp;&nbsp;◦ F2_05 d1: 顚 (U+985A) is a variant form of the printed 顛 (U+985B);<br>&nbsp;&nbsp;◦ photos/F5_02 d1: 立妥適膜衣錠 600mg, where the strength is printed only on the English line and the rule needs it on the same ground-truth name.<br>• **Kept wrong:** F1_10 d1: Gemini wrote 祛 for the printed 袪, a different character (it "corrected" the label).<br>• **After audit:** Gemini 102/122 = 83.6 % [76.0–89.1] digital; 16/17 = 94.1 % [73.0–99.0] photo; 119/140 = 85.0 % [78.2–90.0] all.<br>• **The primary result stays pre-registered:** 82.8 % [75.1–88.5]. The scorer is not changed | The audit checks whether the answer key or the strict rule unfairly failed a correct reading. The changes are reported next to the pre-registered numbers, never instead of them |
| 33 | **Report focuses on 3 configurations: Gemini, Tesseract (tuned), Combined** (user decision, 2026-12-14).<br>• **Main comparison changes** from Gemini vs `tesseract_base` to **Gemini vs `tesseract_tuned`**: `score.py` `COMPARATORS`. Sensitivity checks follow.<br>• **Footnote / backup slide:** the pre-registered comparison vs `tesseract_base` (82.8 vs 7.4 %, +75.4 [65.8–83.8]). Kept in `secondary.csv`.<br>• **Labels:** "Tesseract (tuned)" always carries "rules tuned on the test labels"; the fresh-label result (9.3 %) stays next to it.<br>• **Dropped from main tables and figures:** `tesseract_base` (footnote only) and Sam's parser (already #28). No new data and no Gemini calls | Post-hoc change after the results, but it makes Gemini's comparison harder, not easier: the comparator is OCR's best case. Tesseract's own tuned score is optimistic (fresh labels 9.3 % vs 13.1 %), so it is always shown with that caveat |
| 34 | **Publish the 14 test photos** (user decision, 2026-12-14): the 13 photos of printed mock labels and W7 are committed to the **public** repository, added by name with `git add -f`. `data/photos/` stays in `.gitignore`, so new files are not picked up by accident. The original `Taken_Photos_Prescription.pdf` and the sample cards stay local. Checks before committing: no EXIF, GPS or text metadata in any of the 14 PNGs. Claude did not view W7; the user confirmed it contains no personal information | Lets teammates reproduce every result. The user was told that the repository is public and that publishing is effectively permanent |
| 35 | **Publish the raw outputs and sample cards** (user decision, 2026-12-14): `results/raw/` (727 JSON files, 2.6 MB: every method's answers, Tesseract OCR text, Gemini token counts, timings) and `results/figures/samples/` (6 cards) are removed from `.gitignore` and committed. Checked before committing: no API key, no user name or local path | Anyone can now check every graded answer and re-score without calling Gemini. The cards only show photos that are already published (#34) |

## 2026-12-13: pilot deviations (decided after the 7-label pilot, before the freeze)

| # | Decision | Reason |
|---|---|---|
| 25 | Add sensitivity check `meal_none_as_blank`: Gemini's meal "none" treated as blank. The primary rule (value vs blank = wrong) is unchanged | All 4 of Gemini's pilot errors were meal "none" on labels that print no meal rule; the report should show how much of Gemini's error is this one habit |
| 26 | Baseline: anchor lines with no other line between them are one drug, named by the last one (ANCHOR path only) | Bilingual labels (F1: 藥名 + Drug Name) split one drug into two, and the scorer paired the copy without fields. A bug in the spec's assumption of one anchor per drug. Does not fix F5's split name rows |
| 27 | Network errors, timeouts and HTTP 403/404 from Gemini stop the run instead of being saved as failures | They are infrastructure problems, not reading failures; saved failures are never retried |

## 2026-12-13: photo source

| # | Decision | Reason |
|---|---|---|
| 23 | Use the photos extracted from the shared PDF; no originals. Replaces #11 | The user judged the extracted images good enough (text is sharp at full size) |
| 24 | Feed photos **upright** (the existing crops). Replaces #12 | The PDF images have no orientation tag and are stored sideways, so "as shot" can't reproduce what the app would receive; sideways input would make Tesseract fail on rotation alone |

## 2026-12-13: free plan, privacy and W7

| # | Decision | Reason |
|---|---|---|
| 19 | Replaces #15 on cost: no price calculation. Report $0 on the free plan, daily limits, and tokens per image | The user runs Gemini on the free plan |
| 20 | The privacy row quotes the free-plan terms: Google may use inputs to improve products, human reviewers may read them, and "Do not submit sensitive, confidential, or personal information to the Unpaid Services" ([Gemini API Additional Terms of Service](https://aistudio.google.com/docs/terms), effective 2026-03-23) | Strongest practical difference between the methods; checked on the official page |
| 21 | Before the freeze, check W7 for visible personal information; mask it or exclude W7 from the Gemini run | W7 is a real bag photo, and the free plan must not receive personal information |
| 22 | W7 stays in the test unchanged: the user confirmed it shows no personal information (Claude did not open it) | Closes #21 |

## 2026-12-13: methods review (8 stages)

| # | Decision | Reason |
|---|---|---|
| 1 | Main claim: compare the LLM reader (Gemini) with traditional OCR (Tesseract) | Purpose of the course results section |
| 2 | Traditional side = Sam's parser as shipped **plus** a layout-free baseline (`tesseract_base`) | Sam's parser is expected to reject almost every layout; comparing only against it would be a straw man |
| 3 | Baseline uses Sam's existing word rules (dose, meal, times) without the layout check; no new rules written | Rules written by us from our own labels would overfit; Sam's rules predate the labels |
| 4 | Baseline finds names by anchor words only (藥名 / 品名 / 藥品名稱 / Drug name, or else the first line with TABLETS / CAPSULES / mg / 錠 / 膠囊); **no TFDA dictionary** | All mock drugs come from the same 6,118-drug TFDA list, so a dictionary search would be an unfair advantage |
| 5 | No real bags beyond W7; claim limited to mock labels with real layouts | No access to real bags |
| 6 | ≤ 1 week, no new photos | Deadline |
| 7 | Design A: current 98 images; W1–W6 and simulated damage are future work | Deadline and unknown Gemini quota |
| 8 | Gemini repeated 3× on 26 images (13 photos + their digital twins) | Measure run-to-run variation; no temperature is set in Sam's code |
| 9 | Primary metric: drug fully correct %; everything else secondary | One pre-chosen number prevents choosing the best-looking metric afterwards |
| 10 | Keep the lenient three-meal rule (三餐 = morning + noon + evening); report that type separately; sensitivity check without it | It is what the bag means; neither method was given the rule |
| 11 | Ask for the original phone photos (not the iLovePDF copies) | The PDF compression would mix compression with camera effects |
| 12 | Feed photos **as shot**, no rotation; record each file's EXIF orientation | Closest to the app, which never straightens photos; the orientation tag shows when Tesseract sees sideways text |
| 13 | Pilot on 7 digital labels (F1_01 … F7_01) before freezing; the pilot may fix bugs only | Catch bugs and ceiling or floor effects early without tuning on results |
| 14 | Consensus audit after the full run | Catch answer-sheet errors |
| 15 | Add cost per image (logged token counts × Google's published price, cited on the run date) and a privacy row (cloud vs on-device) | Reviewer's strongest practical point |
| 16 | Primary test: exact McNemar, 2 comparisons, Holm; cluster-bootstrap interval; decision rule requires both p < 0.05 and an interval excluding 0 | Paired yes/no data; F4 drugs share an image |
| 17 | Photos, breakdowns and combined vs Gemini are descriptive only | Power too low (17 photo drugs need a gap of 50+ points) |
| 18 | Full-text CER and WER dropped; name CER used instead | Gemini outputs JSON only; label text has no single reading order; Chinese has no word spaces |
