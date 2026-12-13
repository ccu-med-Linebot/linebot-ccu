# Experiment: Gemini vs Tesseract for reading medicine-bag photos

Written for the report and slides. Each section is short on purpose: one section ≈ one or two slides.
Status: **Method and Setup final (design review 2026-12-13, see `STUDY_DESIGN.md` and `DECISIONS.md`); Results pending the benchmark run** (slots marked `⟨TBD⟩`).

---

## 1. Method

### 1.1 Question
On mock medicine-bag labels that reproduce 7 real Taiwanese bag layouts, how do the app's LLM reader (Gemini) and traditional OCR (Tesseract) differ in field accuracy, especially confidently wrong times and doses, in speed, cost and privacy? And does the difference hold on phone photos of the same labels?

**Scope:** the app's own reader implementations on mock labels with real layouts. Not "LLMs vs OCR" in general, and not real-world accuracy.

### 1.2 Methods compared

| Method | What it is | Output |
|---|---|---|
| **Gemini** | Vision-language model (VLM): reads the image and answers directly in structured fields | JSON: one object per drug |
| **Tesseract** (traditional OCR) | Classic OCR (optical character recognition) on the whole image, then a layout-free rule extractor: Sam's own word rules for dose / meal / times without his layout check, the same OCR text, Sam's own word rules for dose / meal / times without the layout check, names found by anchor words (藥名, 品名, Drug name …), no drug dictionary | JSON: same fields |
| **Tesseract (tuned)** | Same OCR text, rules extended in 5 general categories and **tuned on the test labels**. Secondary result: a best case for rule-based OCR, optimistic by design. Also checked once on 84 **fresh** labels (new drugs and doses, same formats) to see whether the tuning generalises | JSON: same fields |
| **Combined** | What the app actually does: Gemini first; Tesseract fills missing fields, or takes over completely if Gemini fails | JSON: same fields |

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

**Primary metric: drug fully correct %**, the share of drugs with all four fields correct. It was chosen before the run, so no metric can be picked afterwards for looking best.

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
- **Primary test:** on the 122 digital drugs, Gemini vs Tesseract (layout-free), using the exact McNemar test (for paired yes/no results). One comparison, so no multiple-testing correction is needed.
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
| no_meal | 每日一次 中午 | Leave meal blank |

**Time style** (F5 and F7 only, 4 labels each): times printed as words, as ticked pictograms, or both.

**Photos:** 13 labels (all 7 formats and all 6 direction types) printed on A4 at 100 % scale and photographed once each with a phone in normal room light (`clear`). The photos were shared as one PDF (1653 × 1240 pixels per photo, JPEG-compressed). Each photo was extracted, **rotated upright** (lossless 90° turn) and saved as PNG; pages with two labels were cropped into one label per image.

### 2.2 Software and settings

| Item | Value |
|---|---|
| Gemini model | `gemini-3.5-flash-lite` (the app's default) |
| Tesseract | 5.4.0.20240606, languages `chi_tra` + `eng`, page mode `--psm 6` (Sam's settings) |
| App code | `Sam_Function1_LINE_Bot` at commit `042ad20`, unmodified |
| Label generator | `experiments/generate_labels.py`, seed 2026 (identical output on every run) |
| Name matching | Sam's `names.normalize`; predicted and true drugs are paired when fuzzy similarity ≥ 50 |
| Tesseract text level | Name found when partial fuzzy match ≥ 90 |
| Gemini pacing | 5 s pause between calls (free-tier limits) |
| Computer | ⟨TBD from `results/environment.json`: OS, CPU, cores⟩ |
| Run date | ⟨TBD⟩ |

### 2.3 Pipeline (for a diagram slide)

```
generate_labels.py ──► 84 digital labels + answers
        │ print + phone photo
        ▼
photos (13) + W7 ──► build_ground_truth.py ──► ground_truth.csv (98 images, 140 drugs)
                                                    │
run_eval.py: Gemini, Tesseract ──► JSON per image ──┤
run_combined.py: Combined      ──► JSON per image ──┤
run_baseline.py: Tesseract     ─► JSON per image ──┤
                                                    ▼
                          score.py ──► tables (CSV) ──► figures.py / make_report.py
```

---

## 3. Results

⟨TBD after the run. Filled from `results/RESULTS.md` and `results/figures/`.⟩

### 3.1 Accuracy (digital labels, 122 drugs)

| Method | Fully correct % [95 % CI] | Wrong fields % | Name CER (mean) |
|---|---|---|---|
| Gemini | ⟨TBD⟩ | ⟨TBD⟩ | ⟨TBD⟩ |
| Tesseract | ⟨TBD⟩ | ⟨TBD⟩ | ⟨TBD⟩ |
| Tesseract (tuned on test labels; secondary) | ⟨TBD⟩ | ⟨TBD⟩ | ⟨TBD⟩ |
| Combined | ⟨TBD⟩ | ⟨TBD⟩ | ⟨TBD⟩ |

**Primary test:**

| Comparison | Difference [95 % CI] | Adjusted p | Decision |
|---|---|---|---|
| Gemini vs Tesseract | ⟨TBD⟩ | ⟨TBD⟩ | ⟨TBD⟩ |

Key-slide wording (fill in): *On 84 mock labels reproducing 7 real Taiwanese medicine-bag layouts, the app's Gemini reader extracted X % of drugs fully correctly [CI], compared with Y % for traditional OCR (Tesseract with rule-based extraction). The gap was largest on ⟨direction type⟩. These results describe the app's implementations on mock labels, not LLMs versus OCR in general.*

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

### 3.2 Where each method fails
- By direction type: `results/figures/by_direction_type.png` ⟨TBD key finding⟩
- By format: `results/figures/by_format.png` ⟨TBD⟩
- Tesseract: OCR reading vs rule extraction (`text_level.png`) ⟨TBD⟩

### 3.3 Digital vs photo (same 13 labels)
⟨TBD: change in fully correct % per method⟩

### 3.4 Time

| Method | Median s/image | 90th percentile |
|---|---|---|
| Gemini | ⟨TBD⟩ | ⟨TBD⟩ |
| Tesseract | ⟨TBD⟩ | ⟨TBD⟩ |
| Combined | ⟨TBD⟩ | ⟨TBD⟩ |

### 3.4b Consistency, cost and privacy

| | Gemini | Tesseract |
|---|---|---|
| Same answer over 3 runs | ⟨TBD⟩ % | 100 % (deterministic) |
| Cost | $0 on the free plan; tokens per image ⟨TBD⟩; daily request limits apply | $0 (local) |
| Where the photo goes | Google's cloud API | Stays on the device |
| Data use on the free plan | Google may use prompts, images and answers to improve its products, and human reviewers may read them; the terms say: "Do not submit sensitive, confidential, or personal information to the Unpaid Services." | Not applicable |

Source: [Gemini API Additional Terms of Service](https://aistudio.google.com/docs/terms), effective 2026-03-23. Implication: this experiment uses synthetic labels only, but **real patients' bag photos must not go to the free plan**. A real deployment would at least need the paid plan, where Google says it does not use prompts or images to improve its products. The same terms also restrict use "in clinical practice, to provide medical advice"; the team should review this (not a legal conclusion).

### 3.5 Sample results
Images in `results/figures/samples/`, chosen by fixed rules (not hand-picked): both correct, only Gemini correct, Gemini wrong, all failed, the real bag W7, and a pictogram-only label. ⟨TBD: pick 2–3 for slides⟩

### 3.6 Limitations (for the last slide)
- Mock labels are cleaner than real bags: no stamps, handwriting, stickers or fading.
- Only 17 photo drugs and 1 real bag: the photo result is a check, not a precise score (80 % on 17 drugs means 59–94 %).
- All photos were taken in `clear` conditions; tilt, dim light and glare are not tested. Photos were rotated upright, so sideways photos (which the app does not straighten) are not tested. They also passed through PDF compression, so the photo result reflects camera + compression.
- "Traditional OCR" means this one implementation (Tesseract + simple word rules); a stronger OCR (e.g. PaddleOCR) could do better.
- The app's caregiver review step is not modelled, so real harm from wrong fields is probably lower than measured.
- Gemini has no fixed temperature, so answers can vary between runs (measured on 26 images).
- Gemini timing includes the network and depends on the time of day.
- The app's own Tesseract parser (which requires a fixed layout) is not scored: it rejected every pilot label before reading any drug, so it measures layout coverage, not OCR. It still runs inside the Combined method, as in the app.
