# Experiment: Gemini vs Tesseract for reading medicine-bag photos

Written for the report and slides. Each section is short on purpose: one section ≈ one or two slides.
Status: **Method and Setup final (design review 2026-12-13, see `docs/STUDY_DESIGN.md` and `docs/DECISIONS.md`). Results final (full run 2026-12-14, consensus audit 2026-12-14).** Post-freeze changes: deviations #28–33 in `docs/DECISIONS.md`.

---

## 1. Method

### 1.1 Question
On mock medicine-bag labels that reproduce 7 real Taiwanese bag layouts, how do the app's LLM reader (Gemini) and traditional OCR (Tesseract) differ in field accuracy, especially confidently wrong times and doses, in speed, cost and privacy? And does the difference hold on phone photos of the same labels?

**Scope:** the app's own reader implementations on mock labels with real layouts. Not "LLMs vs OCR" in general, and not real-world accuracy.

### 1.2 Configurations compared

The report focuses on **3 configurations** (decision #33):

| Configuration | What it is | Output |
|---|---|---|
| **Gemini** | Vision-language model (VLM): reads the image and answers directly in structured fields | JSON: one object per drug |
| **Tesseract (tuned)\*** (traditional OCR) | Classic OCR (optical character recognition) on the whole image, then a layout-free rule extractor. Words for dose / meal / times, names found by anchor words (藥名, 品名, Drug name …), no drug dictionary. The rules start from Sam's own word rules and were extended in 5 general categories, **tuned on the test labels** (3 rounds). This is the best case for rule-based OCR, optimistic by design | JSON: same fields |
| **Combined** | What the app actually does: Gemini first; Tesseract fills missing fields, or takes over completely if Gemini fails | JSON: same fields |

\* Checked once on 84 **fresh** labels (new drugs and doses, same formats) to see how much of the tuning generalises (3.1b).

**Not in the main comparison:**
- **Tesseract with the untuned rules** (planned before the run). Its comparison is reported as a footnote (3.1).
- **Sam's layout parser:** it rejected every pilot label before reading any drug (#28).

All three return the same JSON fields per drug:

| Field | Meaning | Example |
|---|---|---|
| `name` | Drug name as printed | `NORVASC TABLETS 5MG` |
| `pills_per_dose` | Whole pills per dose | `1` |
| `slots` | Times of day | `morning, evening` |
| `meal` | Before / after meals | `after` |

### 1.3 Ground truth (the correct answers)
- **Only what is printed counts.** If the bag doesn't print a time, the correct answer is "blank", and the reader should return `null`.
- Answers come **automatically from the label generator**, not from manual typing, so there are no typing errors.
- Meal-anchored phrases (每日三餐飯後, "three meals a day after meals") count as morning + noon + evening.
- Half doses (半粒) leave `pills_per_dose` blank, because the app only accepts whole pills.

### 1.4 Metrics

**Primary metric: drug fully correct %**, the share of drugs with all four fields correct. It was chosen before the run, so no metric can be picked afterwards for looking best. **Exception, decided after the results (#36):** when a label prints no meal rule, meal = "none" is accepted as correct (the same as blank). The headline uses this rule, and the strict pre-registered figure is always shown next to it.

**Field outcomes.** Each field of each drug gets one of three outcomes:

| Outcome | Meaning | Why it matters |
|---|---|---|
| ✅ correct | Matches the ground truth (including blank = blank) | — |
| ⬜ abstain | Reader returned blank, but a value was printed | Safe: the app asks the user |
| ❌ wrong | Reader returned a value that differs, or invented one | **Dangerous**: the reminder fires at the wrong time or dose |

**Supporting metrics:**

| Metric | Definition |
|---|---|
| Name CER | Character error rate on the drug name: share of characters wrong (0 = perfect). Example: KOJAR read as K0JAR → 1 of 5 → 0.2 |
| Recall / precision | Drugs found out of drugs on the bag / found drugs that really exist |
| Tesseract text level | Does the drug name appear anywhere in Tesseract's raw OCR text? Separates OCR reading errors from rule-extraction errors |
| Processing time | Seconds per image: median and 90th percentile (the slowest 10 %) |

Every percentage has a **95 % confidence interval** (Wilson method), because the test set is small.

| Also measured | Definition |
|---|---|
| Gemini consistency | Gemini run 3× on 26 images (13 photos + their digital twins): % of drugs with identical answers, and each run's score |
| Cost and limits | Free plan: $0 per image, but with daily request limits. Tokens per image are logged to show the load |
| Privacy | Gemini sends the photo to Google's cloud; Tesseract runs on the device (see 3.4b) |

### 1.5 Statistics
- **Primary test:** on the 122 digital drugs, Gemini vs Tesseract (tuned), using the exact McNemar test (for paired yes/no results). One comparison, so no multiple-testing correction is needed.
  - The pre-registered comparator was the untuned rules.
  - It was switched to the tuned rules after the results (decision #33), because that is the harder test for Gemini.
  - The pre-registered result is reported as a footnote.
- **Effect size:** difference in % with a 95 % cluster-bootstrap interval (resampling whole images, because an F4 bag holds up to 5 drugs).
- **Decision rule:** "Gemini is better" only if the adjusted p < 0.05 **and** the interval excludes 0; otherwise "no detectable difference".
- **Detectable size:** 80 % power to detect a gap of about 13–21 percentage points (simulated). Photos (17 drugs) and subgroups are descriptive only.
- **Sensitivity checks:** without three-meal drugs; single-drug images only; after Sam's safety rules; matching threshold 40 / 60; Gemini runs 2 and 3; Gemini's meal "none" treated as blank (added after the pilot, before the freeze).

**Not used:** full-text CER and WER. Gemini in the app outputs only JSON fields (no raw text); bag text has no single reading order (tables, two columns, two languages); and Chinese has no spaces, so "words" are undefined.

### 1.6 Fairness rules
- All methods read **identical images**.
- Gemini is called **once per image** with its cache cleared, so timings are real.
- Tesseract runs **3 times per image**; accuracy uses run 1, time uses the median.
- The combined method is rebuilt from the saved Gemini answers, so Gemini is not called twice.
- Sam's app code is **not modified**: the results describe the real system. No tuning of the prompt or rules on either side.
- **Pilot, then freeze:** a 7-label pilot may fix bugs only; then answers, scorer and baseline are frozen in a Git commit before the full run. Later changes are logged as deviations.
- **Consensus audit:** fields where all methods agree but the answer sheet differs are checked by eye for answer-sheet errors.

---

## 2. Setup

### 2.1 Test data

| Set | Images | Drugs | Purpose |
|---|---|---|---|
| Digital mock labels | 84 | 122 | **Main comparison** (perfect image quality) |
| Photos of printed mock labels | 13 | 17 | Camera check: same labels, digital vs photo |
| Real bag photo (W7) | 1 | 1 | Real-world example |
| **Total** | **98** | **140** | |

**Mock labels:** 7 formats (F1–F7), each copying the layout of a real public sample bag from a Taiwanese hospital or clinic, 12 labels per format.
- Patients, addresses and phone numbers are masked; every label has a red "MOCK LABEL – FOR TESTING ONLY" footer.
- Drug names are real, taken from the TFDA (Taiwan Food and Drug Administration) drug list that Sam's app already uses (`tfda_lookup.json`).
- F4 bags hold 3–5 drugs; all others hold 1.

**Direction types** (per single-drug format: 4 / 2 / 2 / 1 / 1 / 2 labels):

| Type | Example printed text | What the reader must do |
|---|---|---|
| explicit | 每日兩次 早上、晚上飯後 | Read times and meal |
| three_meals | 每日三餐飯後 | Infer morning + noon + evening |
| freq_only | 一天兩次飯後 | Leave times blank (not printed) |
| half | 每次半粒 | Leave pills blank |
| prn | 需要時服用 (as needed) | Leave times and meal blank |
| no_meal | 每日一次 中午 | Leave meal blank ("none" also accepted, #36) |

**Time style** (F5 and F7 only, 4 labels each): times printed as words, as ticked pictograms, or both.

**Photos:** 13 labels (all 7 formats and all 6 direction types) printed on A4 at 100 % scale and photographed once each with a phone in normal room light (`clear`). The photos were shared as one PDF (1653 × 1240 pixels per photo, JPEG-compressed). Each photo was extracted, **rotated upright** (lossless 90° turn) and saved as PNG; pages with two labels were cropped into one label per image.

### 2.2 Software and settings

| Item | Value |
|---|---|
| Gemini model | `gemini-3.5-flash-lite` (the app's default) |
| Tesseract | 5.4.0.20240606, languages `chi_tra` + `eng`, page mode `--psm 6` (Sam's settings) |
| App code | `Sam_Function1_LINE_Bot` at commit `042ad20`, unmodified. That code now lives in `LINE-Yao/` (renamed on `main`); its reading logic is unchanged (only a blank line, and a Linux-only low CPU priority for OCR), so the results apply to it as well |
| Label generator | `experiments/src/generate_labels.py`, seed 2026 (identical output on every run) |
| Name matching | Sam's `names.normalize`; predicted and true drugs are paired when fuzzy similarity ≥ 50 |
| Tesseract text level | Name found when partial fuzzy match ≥ 90 |
| Gemini pacing | 5 s pause between calls (free-tier limits) |
| Computer | Windows 11 Pro (build 26300), Intel 64-bit CPU (Family 6 Model 142), 8 logical cores; Python 3.14.3 |
| Run date | 2026-12-14. Tesseract OCR before the tuned-rule freeze (`environment.json` records commit c6497a9); Gemini run on commit 83d23a5 (code identical to the freeze c31465d) |

### 2.3 Pipeline (for a diagram slide)

```
src/generate_labels.py ──► 84 digital labels + answers
        │ print + phone photo
        ▼
photos (13) + W7 ──► src/build_ground_truth.py ──► ground_truth.csv (98 images, 140 drugs)
                                                    │
src/run_eval.py: Gemini, Tesseract ──► JSON per image ─┤
src/run_combined.py: Combined      ──► JSON per image ─┤
src/run_tuned.py: Tesseract (tuned) ─► JSON per image ─┤
                                                    ▼
                          src/score.py ──► tables (CSV) ──► src/figures.py / src/make_report.py
```

---

## 3. Results

Source of every number: `results/RESULTS.md` and `results/*.csv` (commit bdfbc28); figures in `results/figures/`. 98 images, 140 drugs, no failed or skipped image. Four temporary Google "server busy" (503) errors were waited out; no daily limit was reached.

### 3.1 Accuracy (digital labels, 122 drugs)

| Configuration | Fully correct, headline rule (#36) | Fully correct, strict pre-registered | Wrong fields % (headline / strict) | Name CER (mean) |
|---|---|---|---|---|
| Gemini | **91.8 %** (112) [85.6–95.5] | 82.8 % (101) [75.1–88.5] | 1.8 % / 4.1 % | 0.053 |
| Tesseract (tuned)\* | **13.1 %** (16) [8.2–20.2] | 13.1 % (16) [8.2–20.2] | 8.0 % (and 19 drugs not found at all) | 0.440 |
| Combined | 91.8 % (112) [85.6–95.5] | 82.8 % (101) [75.1–88.5] | 1.8 % / 4.1 % | 0.053 |

\* Rules tuned on the digital test labels, so this score is optimistic: on 84 fresh labels the same rules scored 9.3 % (3.1b).

**Headline rule (#36, decided after the results):** when the label prints no meal rule, Gemini's meal = "none" counts as correct. All 11 drugs that separate the two columns (112 − 101) are this case; Tesseract (tuned) scores the same under both rules. Headline numbers come from re-scoring the saved raw outputs with `meal_none_to_blank` (the `meal_none_as_blank` row of `sensitivity.csv`); `score.py` itself is unchanged.

**How to read the columns:**
- **Wrong fields %:** the share of graded fields (name, pills, times, meal) answered wrongly, among the drugs each configuration found.
- **Name CER:** character error rate of the name, from 0 (perfect) to 1.

**Combined equals Gemini on every image.** The app's gap-filling step ran Tesseract on all 98 images but changed no answer. The full Tesseract fallback never triggered, because Gemini always answered.

**Per field (digital):**

| Field | Gemini | Tesseract (tuned)\* |
|---|---|---|
| Name | 98 % | 79 % |
| Pills per dose | 99 % | 40 % |
| Times | 94 % | 59 % |
| Meal | 100 % (strict: 91 %) | 65 % |

Percentages are of the drugs each configuration found.

**After the consensus audit (decision #32), strict rule:** Gemini 83.6 % (102) [76.0–89.1]. One name was a variant form of the same character. The audit is reported against the strict figure (82.8 %).

**Main test:**

| Comparison | Difference [95 % CI] | p | Decision |
|---|---|---|---|
| Gemini vs Tesseract (tuned), headline rule (#36) | **+78.7 points** [69.3–86.6] | p < 0.001 (exact McNemar: 98 drugs only Gemini right, 2 only Tesseract right) | **Gemini better** |
| Gemini vs Tesseract (tuned), strict pre-registered | +69.7 points [58.8–79.1] | p < 0.001 (exact McNemar: 90 drugs only Gemini right, 5 only Tesseract right) | **Gemini better** |

**Sensitivity checks** (strict rule): all 8 give the same decision (Gemini vs Tesseract (tuned)):
- no three-meal drugs: 79.6 vs 13.6 %;
- single-drug labels only: 83.3 vs 20.8 %;
- after the app's checks: 78.7 vs 13.1 %;
- name pairing threshold 40 or 60: unchanged;
- meal "none" counted as blank: **91.8** vs 13.1 % (now the headline, #36);
- Gemini repeat runs 2 and 3, on a subset: 72.2 vs 16.7 % and 88.2 vs 11.8 %.

**Footnote: the pre-registered comparison (decision #33).** Before the run, the plan compared Gemini with Tesseract using the **untuned** rules (strict meal rule): 82.8 % vs **7.4 %** [3.9–13.4], difference +75.4 points [65.8–83.8], p < 0.001, Gemini better. The decision is the same with either comparator.

Key-slide wording: *On 84 mock labels reproducing 7 real Taiwanese medicine-bag layouts, the app's Gemini reader extracted 91.8 % of drugs fully correctly [85.6–95.5] (82.8 % if a "no meal rule" answer on a label that prints none is counted wrong), compared with 13.1 % [8.2–20.2] for traditional OCR: Tesseract with rules tuned on these same labels, which drop to 9.3 % on fresh labels. The gap was largest on three-meal directions (100 % vs 10 %). These results describe the app's implementations on mock labels, not LLMs versus OCR in general.*

Figure: `results/figures/fields_raw.png` (correct / abstain / wrong per field).

### 3.1b Does tuning the Tesseract rules generalise? (fresh-label check, final)

**Setup:**
- After the tuned rules were frozen (commit c31465d), 84 **new** labels were generated: seed 2027, same 7 formats and the same mix of direction types, **no drug shared with the test set** (overlap 0). They hold 118 drugs.
- Both Tesseract rule sets were run on them once, with no changes afterwards. Tesseract only; no Gemini.
- Source: `results/fresh_check.csv`.

| Rule set | Test labels (122 drugs) | Fresh labels (118 drugs) |
|---|---|---|
| Tesseract (pre-registered) | 7.4 % (9) [3.9–13.4] | 7.6 % (9) [4.1–13.9] |
| Tesseract (tuned on test labels) | 13.1 % (16) [8.2–20.2] | 9.3 % (11) [5.3–15.9] |

Fully correct % (count) [95 % Wilson interval].

**Per field, fresh labels (test labels in brackets):**

| Field | Pre-registered | Tuned |
|---|---|---|
| Name | 83.8 % (81.0) | 78.2 % (78.6) |
| Pills per dose | 18.8 % (23.8) | 32.7 % (39.8) |
| Times | 31.2 % (32.1) | 56.4 % (59.2) |
| Meal | 60.0 % (56.0) | 60.4 % (65.0) |

**What it shows:**
- The pre-registered rules score the same on new labels, so they were not fitted to the test set.
- The tuned rules keep most of their **per-field** gains on new drugs and doses: pills +14 points and times +25 points (vs +16 and +27 on the test set).
- Their **fully-correct** gain shrinks from +5.7 to +1.7 points, so part of that gain came from fitting the test labels.
- In both cases, rule-based OCR stays around 10 % of drugs fully correct.

All intervals overlap, so the differences between rule sets are not statistically clear. This only covers the same 7 formats; other hospitals' layouts are untested.

### 3.2 Where each configuration fails
- **By direction type** (`by_direction_type.png`, digital + photo, raw stage):
  - Gemini is strong when the times are printed: explicit 95.9 %, three meals 100 %, half pill 92.3 %.
  - It is weakest on two types:
    - **no meal printed, 60.0 % strict / 96.0 % headline rule:** in 36 % of these drugs Gemini answers meal = "none" instead of leaving it blank, which the headline rule (#36) accepts;
    - **frequency only, 66.7 %:** in 33 % of these drugs it **invents a time of day**, e.g. "一天一次飯前" becomes "morning". That is a confidently wrong answer that would trigger a reminder at a time the label never gave.
  - Tesseract (tuned) is 8–18 % on every type.
- **By format** (`by_format.png`):
  - Gemini scores 71–100 % on every layout; the lowest are F7 (71.4 %) and F2 (73.3 %).
  - **Tesseract (tuned) works mainly on F1** (69.2 %), the simplest layout, with a 藥名 line and the phrase 每次N粒. It scores 26.7 % on F2 and **0–7 % on the other 5 layouts**.
- **Tesseract, OCR reading vs rule extraction** (`text_level.png`; this measures raw OCR text, so it doesn't depend on the rules):
  - Tesseract's raw text contains the drug name for **77.9 %** of digital drugs (Gemini name correct: 98.4 %). F1–F3 reach 92–100 %, but F4 and F7 only 64 % and 57 %.
  - Even the tuned rules turn this into only 13.1 % fully correct drugs.
  - So Tesseract mostly *sees* the text; the loss comes from turning it into dose and times. The dose was read for only 40 % of found drugs, often because 次 is misread (欣, 灰, 災 …).

### 3.3 Digital vs photo (same 13 labels)

The same 13 labels (17 drugs), raw stage:

| Configuration | Digital | Photo |
|---|---|---|
| Gemini | 100 % (strict 70.6 %) | 94.1 % (strict 88.2 %) |
| Tesseract (tuned)\* | 11.8 % | 0.0 % |
| Combined | 100 % (strict 70.6 %) | 94.1 % (strict 88.2 %) |

\* Rules tuned on the digital test labels, so this score is optimistic: on 84 fresh labels the same rules scored 9.3 % (3.1b).

- **Tesseract drops to zero on photos.** Its names fall to 42 % correct.
- **Gemini barely changes on photos.** Under the headline rule it loses one drug (100 → 94.1 %). Under the strict rule the photo score was 17.6 points *higher*, most likely run-to-run variation in meal "none" answers: Gemini gave identical answers across 3 runs for only 73.5 % of drugs (3.4b), and 17 drugs is a small sample.
- **All photo drugs** (17): Gemini 94.1 % [73.0–99.0] under the headline rule; strict 88.2 % [65.7–96.7], and 94.1 % after the audit.
- **The real bag W7** (1 drug): Gemini is correct. Tesseract (tuned) finds one drug, but misreads its name and reads none of its other fields.

### 3.4 Time

| Configuration | Median s/image | 90th percentile |
|---|---|---|
| Gemini | 2.13 | 3.01 |
| Tesseract (tuned) | 3.81 | 5.56 |
| Combined | 6.42 | 8.88 |

Digital labels, seconds per image (`time.png`).
- **Gemini** time includes the network round trip to Google; the 5 s pause between calls is not counted.
- **Tesseract** is OCR plus rules on this laptop, median of 3 runs.
- **Combined** is slower than Gemini alone because the app also runs Tesseract to fill gaps, even though nothing needed filling here.

### 3.4b Consistency, cost and privacy

| | Gemini | Tesseract |
|---|---|---|
| Same answer over 3 runs | **73.5 %** of 34 drugs [56.9–85.4]; run 1/2/3 fully correct: 79.4 / 76.5 / 85.3 % | 100 % (deterministic) |
| Cost | $0 on the free plan; about 1,750 tokens per image (mean; 1,545 in, 207 out); daily request limits apply | $0 (local) |
| Where the photo goes | Google's cloud API | Stays on the device |
| Data use on the free plan | Google may use prompts, images and answers to improve its products, and human reviewers may read them; the terms say: "Do not submit sensitive, confidential, or personal information to the Unpaid Services." | Not applicable |

Source: [Gemini API Additional Terms of Service](https://aistudio.google.com/docs/terms), effective 2026-03-23. Implication: this experiment uses synthetic labels only, but **real patients' bag photos must not go to the free plan**. A real deployment would at least need the paid plan, where Google says it does not use prompts or images to improve its products. The same terms also restrict use "in clinical practice, to provide medical advice"; the team should review this (not a legal conclusion).

### 3.5 Sample results
Images in `results/figures/samples/`, chosen by fixed rules (not hand-picked): both correct, only Gemini correct, Gemini wrong, all failed, the real bag W7, and a pictogram-only label. Cards made, as `<category>_<image>.png`: B_F1_03, B_F2_01, C_F5_02, C_F7_06, E_W7, G_F5_05. No card for "both correct" or "all failed": neither happened on photos.

**Suggested for slides:**
1. **E_W7:** the real bag. Gemini is right; Tesseract (tuned) misreads the name and every field.
2. **B_F1_03:** Gemini fully right and Tesseract wrong, on the same photo.
3. **C_F7_06:** meal "none" on a label that prints no meal. Wrong under the strict rule; correct under the headline rule (#36). The card image still marks it as wrong; the slide shows it as correct.

(C_F5_02 shows the strength grading case that the audit counted as correct.)

The cards contain the phone photos and stay local; they are not in Git.

### 3.6 Limitations (for the last slide)
- Mock labels are cleaner than real bags: no stamps, handwriting, stickers or fading.
- Only 17 photo drugs and 1 real bag: the photo result is a check, not a precise score (80 % on 17 drugs means 59–94 %).
- All photos were taken in `clear` conditions; tilt, dim light and glare are not tested. Photos were rotated upright, so sideways photos (which the app does not straighten) are not tested. They also passed through PDF compression, so the photo result reflects camera + compression.
- "Traditional OCR" means this one implementation (Tesseract + simple word rules); a stronger OCR (e.g. PaddleOCR) could do better.
- The app's caregiver review step is not modelled, so real harm from wrong fields is probably lower than measured.
- Gemini has no fixed temperature, so answers vary between runs: only 73.5 % of drugs got identical answers in 3 runs (26 images). A single run's score can move by several points.
- Gemini's errors are the confidently wrong kind:
  - it invents a time of day when only a frequency is printed;
  - it answers meal "none" when nothing is printed (accepted by the headline rule, #36, but in the app this skips the caregiver's prompt to choose a meal rule);
  - it once "corrected" a printed character into a more common one (袪 → 祛), which would break a drug-dictionary lookup.
- **The Tesseract rules in the main comparison were tuned on the test labels**, so its 13.1 % is optimistic: on fresh labels it reaches 9.3 % (3.1b). The untuned, pre-registered rules score 7.4 %.
- **The meal scoring rule was relaxed after the results** (#36): the headline 91.8 % accepts "none" when no meal rule is printed. The strict pre-registered 82.8 % is reported next to it; the decision is the same.
- **The main comparator was changed after the results** (#33). It's the harder test for Gemini, and the decision is the same with the pre-registered comparator.
- Gemini's grading was checked by a consensus audit with the user (#32). The audit counts 2 strict name failures as correct, reported separately; the pre-registered numbers are unchanged.
- Gemini timing includes the network and depends on the time of day.
- The app's own Tesseract parser (which requires a fixed layout) is not scored: it rejected every pilot label before reading any drug, so it measures layout coverage, not OCR. It still runs inside the Combined method, as in the app.
