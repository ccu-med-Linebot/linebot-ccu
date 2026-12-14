# Study design: Gemini vs Tesseract for medicine-bag reading

Agreed 2026-12-13 after an 8-stage methods review. Decisions and their reasons are listed in `DECISIONS.md`.

## 1. Question
On mock medicine-bag labels that reproduce 7 real Taiwanese bag layouts, how do the app's vision-language model reader (Gemini) and traditional OCR (Tesseract with a layout-free rule extractor) differ in

- **field-level accuracy**, especially confidently wrong times and doses;
- **processing time**, plus practical cost (free plan) and privacy;

and does the difference hold on phone photos of the same labels?

**Scope of the claim:** the app's own reader implementations on mock labels with real layouts. Not "LLMs vs OCR" in general, and not real-world accuracy.

## 2. Design
**Paired benchmark (within-image):** every method reads every image, so each image is its own control.

| Method | Description |
|---|---|
| `gemini` | `f1_prepare.vlm._gemini`, Sam's prompt, model `gemini-3.5-flash-lite`, unchanged |
| *(not scored)* | `tesseract`: Tesseract + Sam's layout parser. Still run, because its OCR text feeds `tesseract_base`; dropped from scoring by deviation #28 |
| `tesseract_base` | Layout-free baseline: the same Tesseract text, Sam's own word rules for dose / meal / times without the layout check, names found by anchor words only (no drug dictionary) |
| `combined` | The app's real path: Gemini, then Tesseract gap-filling or full fallback (`vlm.extract_drugs` logic, rebuilt offline) |

**Test set (98 images, 140 drugs):**

| Set | Images | Drugs | Role |
|---|---|---|---|
| Digital mock labels | 84 | 122 | Primary analysis |
| Photos of printed labels (extracted from the shared PDF, rotated upright) | 13 | 17 | Descriptive camera check, paired with their digital versions |
| W7 real bag photo | 1 | 1 | Illustration only |

## 3. Variables
- **Independent:** reading method (4 levels).
- **Primary outcome:** drug fully correct (name, pills per dose, times, meal all correct), `raw` stage, Gemini run 1.
- **Secondary outcomes:**
  - per-field outcome (correct / abstain / wrong);
  - name CER;
  - seconds per image;
  - Gemini agreement over 3 runs;
  - tokens per image (cost is $0 on the free plan).
- **Moderators (breakdowns):** direction type, format, time style, drugs per label, digital vs photo.
- **Mediators (explanations):**
  - OCR text quality (name found in raw text);
  - parser rejection (`LayoutReview`);
  - combined path taken.

## 4. Controls
- Sam's prompt and rules are used unchanged; no tuning on either side.
- **Pilot, then freeze:**
  - pilot on 7 digital labels (F1_01 … F7_01), all methods;
  - the pilot may fix **bugs only**;
  - then the answer sheet, scorer, baseline and tests are frozen in a Git commit before the full run;
  - later changes are logged as deviations.
- Primary result uses **Gemini run 1 only**; runs 2–3 on 26 images (13 photos + their 13 digital twins) measure agreement.
- Photos: extracted from the shared PDF (1653 × 1240, JPEG), **rotated upright** and saved as PNG; only the two-label pages are cropped. Orientation is not tested; photo results reflect camera + PDF compression.
- Timing:
  - one machine and one network, with call times logged;
  - Tesseract runs 3× per image and the median is used;
  - Gemini's cache is cleared before every call.
- Raw answers are saved, so re-scoring never needs new model calls.

## 5. Analysis

**Primary:**

| Item | Choice |
|---|---|
| Data | 122 digital drugs |
| Comparison | `gemini` vs `tesseract_base` (one comparison; deviation #28) |
| Test | Exact McNemar test at α = 0.05 (Holm over one comparison = unchanged p) |
| Effect size | Paired difference in % with a 95 % cluster-bootstrap interval (resampling images; 10,000 resamples; seed 2026) |
| Errors and crashes | Count as not correct |
| Decision rule | "Gemini is better" only if Holm-adjusted p < 0.05 **and** the interval excludes 0; otherwise "no detectable difference" (never "equal") |

**Secondary (descriptive, with 95 % Wilson or bootstrap intervals, no significance tests):**
- per-field outcomes; breakdowns; name CER; time (median, 90th percentile);
- combined vs Gemini; digital vs photo on the same 13 labels;
- Gemini agreement and per-run score; tokens per image; privacy terms ([Gemini API Additional Terms of Service](https://aistudio.google.com/docs/terms), effective 2026-03-23);
- text-level OCR metric.

**Sensitivity checks of the primary conclusion:**
1. without three-meal drugs;
2. single-drug images only;
3. the `checked` stage;
4. pairing threshold 40 and 60;
5. Gemini runs 2 and 3.

**Consensus audit:** every field where all methods agree with each other but not with the answer sheet is checked by eye for answer-sheet errors.

## 6. Sample size (simulated, exact McNemar, 80 % power, α = 0.025, 5,000 simulations, methods assumed independent, which is conservative)

| n | Minimum detectable difference |
|---|---|
| 122 digital drugs | +13 pts (Tesseract at 5 %) to +21 pts (at 40 %) |
| 72 single-drug images | +19 to +27 pts |
| 17 photo drugs | +53 pts or more: no test |

The 95 % Wilson interval at 80 % observed is 72–86 % for n = 122, 59–94 % for n = 17, and 49–97 % for n = 7.

## 7. Threats, ranked
1. Mock labels are not real bags (external).
2. "Traditional OCR" means one implementation: Tesseract + simple word rules (construct).
3. Small, clustered sample with many breakdowns (statistical).
4. Photos passed through PDF compression and were rotated upright, so the photo check mixes camera and compression and does not test orientation (internal / ecological).
5. Lab vs app: no caregiver review, unknown LINE processing (ecological).
6. Gemini randomness.
7. Grading rules chosen by us.
8. Time depends on this machine and network.
9. Matching thresholds.
10. Model drift.
11. Mock text read as drugs.

## 8. Future work
- Real bags (W1–W6 public samples first).
- Simulated or real varied photo conditions.
- A stronger OCR baseline such as PaddleOCR.
