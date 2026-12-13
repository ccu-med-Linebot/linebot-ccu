# Experimental Results: Gemini vs Tesseract

## 1. Test set

| Dimension | Value | Images | Drugs |
| --- | --- | --- | --- |
| source | mock_digital | 84 | 122 |
| source | mock_photo | 13 | 17 |
| source | web_photo | 1 | 1 |
| condition | digital | 84 | 122 |
| condition | clear | 13 | 17 |
| condition | original | 1 | 1 |
| format | F1 | 13 | 13 |
| format | F2 | 15 | 15 |
| format | F3 | 13 | 13 |
| format | F4 | 13 | 55 |
| format | F5 | 14 | 14 |
| format | F6 | 15 | 15 |
| format | F7 | 14 | 14 |
| format | web | 1 | 1 |
| direction_type | explicit | 41 | 49 |
| direction_type | three_meals | 17 | 20 |
| direction_type | freq_only | 20 | 21 |
| direction_type | half | 11 | 13 |
| direction_type | prn | 11 | 11 |
| direction_type | no_meal | 21 | 25 |
| direction_type | web | 1 | 1 |
| time_style | text | 10 | 10 |
| time_style | symbols | 9 | 9 |
| time_style | both | 9 | 9 |
| time_style | (none) | 70 | 112 |
| **total** | **all** | **98** | **140** |

> Label layouts and institution names reproduce publicly available sample medicine bags (sources cited); all drug, dose, patient and contact data are synthetic, and every label is marked MOCK. The pictograms in F5 and F7 are simple drawings made for this project; only the idea of ticked picture boxes comes from the real bags.

## 2. Environment

| Key | Value |
| --- | --- |
| os | Windows-11-10.0.26300-SP0 |
| cpu | Intel64 Family 6 Model 142 Stepping 10, GenuineIntel |
| cpu_count | 8 |
| python | 3.14.3 |
| tesseract_version | tesseract v5.4.0.20240606 |
| gemini_model | gemini-3.5-flash-lite |
| sam_commit | 042ad20d67aea5a8fc9df32e92754b13fcd0e925 |
| git_head | c6497a96f686d4e467a021409e2b52547577d9c7 |
| date | 2026-12-14 |

## 3. Accuracy per source

### Stage: `raw`

| Source | Method | Images / Drugs | Drug fully correct [95% CI] | Image fully correct [95% CI] | Recall | Precision | Failure | Name CER (mean/med) | meal='none' |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mock_digital | Gemini | 84 / 122 | 82.8% [75.1–88.5] | 78.6% [68.7–86.0] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 11 |
| mock_digital | Tesseract (pre-registered) | 84 / 122 | 7.4% [3.9–13.4] | 10.7% [5.7–19.1] | 68.9% | 58.3% | 2.4% | 0.446 / 0.594 | 0 |
| mock_digital | Tesseract (tuned on test labels) [secondary/exploratory] | 84 / 122 | 13.1% [8.2–20.2] | 17.9% [11.1–27.4] | 84.4% | 91.2% | 0.0% | 0.440 / 0.538 | 0 |
| mock_digital | Combined | 84 / 122 | 82.8% [75.1–88.5] | 78.6% [68.7–86.0] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 11 |
| mock_photo | Gemini | 13 / 17 | 88.2% [65.7–96.7] | 84.6% [57.8–95.7] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 1 |
| mock_photo | Tesseract (pre-registered) | 13 / 17 | 0.0% [0.0–18.4] | 0.0% [0.0–22.8] | 88.2% | 62.5% | 7.7% | 0.531 / 0.609 | 0 |
| mock_photo | Tesseract (tuned on test labels) [secondary/exploratory] | 13 / 17 | 0.0% [0.0–18.4] | 0.0% [0.0–22.8] | 70.6% | 80.0% | 7.7% | 0.526 / 0.586 | 0 |
| mock_photo | Combined | 13 / 17 | 88.2% [65.7–96.7] | 84.6% [57.8–95.7] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 1 |
| web_photo | Gemini | 1 / 1 | 100.0% [20.7–100.0] | 100.0% [20.7–100.0] | 100.0% | 100.0% | 0.0% | 0.000 / 0.000 | 0 |
| web_photo | Tesseract (pre-registered) | 1 / 1 | 0.0% [0.0–79.3] | 0.0% [0.0–79.3] | 0.0% | — | 100.0% | — / — | 0 |
| web_photo | Tesseract (tuned on test labels) [secondary/exploratory] | 1 / 1 | 0.0% [0.0–79.3] | 0.0% [0.0–79.3] | 100.0% | 100.0% | 0.0% | 0.182 / 0.182 | 0 |
| web_photo | Combined | 1 / 1 | 100.0% [20.7–100.0] | 100.0% [20.7–100.0] | 100.0% | 100.0% | 0.0% | 0.000 / 0.000 | 0 |
| all | Gemini | 98 / 140 | 83.6% [76.6–88.8] | 79.6% [70.6–86.4] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 12 |
| all | Tesseract (pre-registered) | 98 / 140 | 6.4% [3.4–11.8] | 9.2% [4.9–16.5] | 70.7% | 58.9% | 4.1% | 0.459 / 0.600 | 0 |
| all | Tesseract (tuned on test labels) [secondary/exploratory] | 98 / 140 | 11.4% [7.2–17.8] | 15.3% [9.5–23.7] | 82.9% | 89.9% | 1.0% | 0.447 / 0.538 | 0 |
| all | Combined | 98 / 140 | 83.6% [76.6–88.8] | 79.6% [70.6–86.4] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 12 |

### Stage: `checked`

| Source | Method | Images / Drugs | Drug fully correct [95% CI] | Image fully correct [95% CI] | Recall | Precision | Failure | Name CER (mean/med) | meal='none' |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mock_digital | Gemini | 84 / 122 | 78.7% [70.6–85.0] | 72.6% [62.3–81.0] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 11 |
| mock_digital | Tesseract (pre-registered) | 84 / 122 | 7.4% [3.9–13.4] | 10.7% [5.7–19.1] | 68.9% | 58.3% | 2.4% | 0.446 / 0.594 | 0 |
| mock_digital | Tesseract (tuned on test labels) [secondary/exploratory] | 84 / 122 | 13.1% [8.2–20.2] | 17.9% [11.1–27.4] | 84.4% | 91.2% | 0.0% | 0.440 / 0.538 | 0 |
| mock_digital | Combined | 84 / 122 | 78.7% [70.6–85.0] | 72.6% [62.3–81.0] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 11 |
| mock_photo | Gemini | 13 / 17 | 82.4% [59.0–93.8] | 76.9% [49.7–91.8] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 1 |
| mock_photo | Tesseract (pre-registered) | 13 / 17 | 0.0% [0.0–18.4] | 0.0% [0.0–22.8] | 88.2% | 62.5% | 7.7% | 0.531 / 0.609 | 0 |
| mock_photo | Tesseract (tuned on test labels) [secondary/exploratory] | 13 / 17 | 0.0% [0.0–18.4] | 0.0% [0.0–22.8] | 70.6% | 80.0% | 7.7% | 0.526 / 0.586 | 0 |
| mock_photo | Combined | 13 / 17 | 82.4% [59.0–93.8] | 76.9% [49.7–91.8] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 1 |
| web_photo | Gemini | 1 / 1 | 100.0% [20.7–100.0] | 100.0% [20.7–100.0] | 100.0% | 100.0% | 0.0% | 0.000 / 0.000 | 0 |
| web_photo | Tesseract (pre-registered) | 1 / 1 | 0.0% [0.0–79.3] | 0.0% [0.0–79.3] | 0.0% | — | 100.0% | — / — | 0 |
| web_photo | Tesseract (tuned on test labels) [secondary/exploratory] | 1 / 1 | 0.0% [0.0–79.3] | 0.0% [0.0–79.3] | 100.0% | 100.0% | 0.0% | 0.182 / 0.182 | 0 |
| web_photo | Combined | 1 / 1 | 100.0% [20.7–100.0] | 100.0% [20.7–100.0] | 100.0% | 100.0% | 0.0% | 0.000 / 0.000 | 0 |
| all | Gemini | 98 / 140 | 79.3% [71.8–85.2] | 73.5% [64.0–81.2] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 12 |
| all | Tesseract (pre-registered) | 98 / 140 | 6.4% [3.4–11.8] | 9.2% [4.9–16.5] | 70.7% | 58.9% | 4.1% | 0.459 / 0.600 | 0 |
| all | Tesseract (tuned on test labels) [secondary/exploratory] | 98 / 140 | 11.4% [7.2–17.8] | 15.3% [9.5–23.7] | 82.9% | 89.9% | 1.0% | 0.447 / 0.538 | 0 |
| all | Combined | 98 / 140 | 79.3% [71.8–85.2] | 73.5% [64.0–81.2] | 100.0% | 100.0% | 0.0% | 0.053 / 0.000 | 12 |

## 4. Per-field outcomes (correct / abstain / wrong % of paired drugs)

### Stage: `raw`

| Source | Method | Paired / GT | Name (C/A/W) | Pills/dose (C/A/W) | Slots (C/A/W) | Meal (C/A/W) | meal='none' |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mock_digital | Gemini | 122 / 122 | 98.4 / 0.0 / 1.6% | 99.2 / 0.8 / 0.0% | 94.3 / 0.0 / 5.7% | 91.0 / 0.0 / 9.0% | 11 |
| mock_digital | Tesseract (pre-registered) | 84 / 122 | 81.0 / 0.0 / 19.0% | 23.8 / 76.2 / 0.0% | 32.1 / 57.1 / 10.7% | 56.0 / 42.9 / 1.2% | 0 |
| mock_digital | Tesseract (tuned on test labels) [secondary/exploratory] | 103 / 122 | 78.6 / 0.0 / 21.4% | 39.8 / 60.2 / 0.0% | 59.2 / 30.1 / 10.7% | 65.0 / 35.0 / 0.0% | 0 |
| mock_digital | Combined | 122 / 122 | 98.4 / 0.0 / 1.6% | 99.2 / 0.8 / 0.0% | 94.3 / 0.0 / 5.7% | 91.0 / 0.0 / 9.0% | 11 |
| mock_photo | Gemini | 17 / 17 | 94.1 / 0.0 / 5.9% | 100.0 / 0.0 / 0.0% | 100.0 / 0.0 / 0.0% | 94.1 / 0.0 / 5.9% | 1 |
| mock_photo | Tesseract (pre-registered) | 15 / 17 | 40.0 / 0.0 / 60.0% | 6.7 / 93.3 / 0.0% | 33.3 / 60.0 / 6.7% | 46.7 / 53.3 / 0.0% | 0 |
| mock_photo | Tesseract (tuned on test labels) [secondary/exploratory] | 12 / 17 | 41.7 / 0.0 / 58.3% | 33.3 / 66.7 / 0.0% | 25.0 / 58.3 / 16.7% | 66.7 / 33.3 / 0.0% | 0 |
| mock_photo | Combined | 17 / 17 | 94.1 / 0.0 / 5.9% | 100.0 / 0.0 / 0.0% | 100.0 / 0.0 / 0.0% | 94.1 / 0.0 / 5.9% | 1 |
| all | Gemini | 140 / 140 | 97.9 / 0.0 / 2.1% | 99.3 / 0.7 / 0.0% | 95.0 / 0.0 / 5.0% | 91.4 / 0.0 / 8.6% | 12 |
| all | Tesseract (pre-registered) | 99 / 140 | 74.7 / 0.0 / 25.3% | 21.2 / 78.8 / 0.0% | 32.3 / 57.6 / 10.1% | 54.5 / 44.4 / 1.0% | 0 |
| all | Tesseract (tuned on test labels) [secondary/exploratory] | 116 / 140 | 74.1 / 0.0 / 25.9% | 38.8 / 61.2 / 0.0% | 55.2 / 33.6 / 11.2% | 64.7 / 35.3 / 0.0% | 0 |
| all | Combined | 140 / 140 | 97.9 / 0.0 / 2.1% | 99.3 / 0.7 / 0.0% | 95.0 / 0.0 / 5.0% | 91.4 / 0.0 / 8.6% | 12 |

### Stage: `checked`

| Source | Method | Paired / GT | Name (C/A/W) | Pills/dose (C/A/W) | Slots (C/A/W) | Meal (C/A/W) | meal='none' |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mock_digital | Gemini | 122 / 122 | 98.4 / 0.0 / 1.6% | 99.2 / 0.8 / 0.0% | 89.3 / 4.9 / 5.7% | 91.0 / 0.0 / 9.0% | 11 |
| mock_digital | Tesseract (pre-registered) | 84 / 122 | 81.0 / 0.0 / 19.0% | 23.8 / 76.2 / 0.0% | 32.1 / 57.1 / 10.7% | 56.0 / 42.9 / 1.2% | 0 |
| mock_digital | Tesseract (tuned on test labels) [secondary/exploratory] | 103 / 122 | 78.6 / 0.0 / 21.4% | 39.8 / 60.2 / 0.0% | 59.2 / 30.1 / 10.7% | 65.0 / 35.0 / 0.0% | 0 |
| mock_digital | Combined | 122 / 122 | 98.4 / 0.0 / 1.6% | 99.2 / 0.8 / 0.0% | 89.3 / 4.9 / 5.7% | 91.0 / 0.0 / 9.0% | 11 |
| mock_photo | Gemini | 17 / 17 | 94.1 / 0.0 / 5.9% | 100.0 / 0.0 / 0.0% | 94.1 / 5.9 / 0.0% | 94.1 / 0.0 / 5.9% | 1 |
| mock_photo | Tesseract (pre-registered) | 15 / 17 | 40.0 / 0.0 / 60.0% | 6.7 / 93.3 / 0.0% | 33.3 / 60.0 / 6.7% | 46.7 / 53.3 / 0.0% | 0 |
| mock_photo | Tesseract (tuned on test labels) [secondary/exploratory] | 12 / 17 | 41.7 / 0.0 / 58.3% | 33.3 / 66.7 / 0.0% | 25.0 / 58.3 / 16.7% | 66.7 / 33.3 / 0.0% | 0 |
| mock_photo | Combined | 17 / 17 | 94.1 / 0.0 / 5.9% | 100.0 / 0.0 / 0.0% | 94.1 / 5.9 / 0.0% | 94.1 / 0.0 / 5.9% | 1 |
| all | Gemini | 140 / 140 | 97.9 / 0.0 / 2.1% | 99.3 / 0.7 / 0.0% | 90.0 / 5.0 / 5.0% | 91.4 / 0.0 / 8.6% | 12 |
| all | Tesseract (pre-registered) | 99 / 140 | 74.7 / 0.0 / 25.3% | 21.2 / 78.8 / 0.0% | 32.3 / 57.6 / 10.1% | 54.5 / 44.4 / 1.0% | 0 |
| all | Tesseract (tuned on test labels) [secondary/exploratory] | 116 / 140 | 74.1 / 0.0 / 25.9% | 38.8 / 61.2 / 0.0% | 55.2 / 33.6 / 11.2% | 64.7 / 35.3 / 0.0% | 0 |
| all | Combined | 140 / 140 | 97.9 / 0.0 / 2.1% | 99.3 / 0.7 / 0.0% | 90.0 / 5.0 / 5.0% | 91.4 / 0.0 / 8.6% | 12 |

## 5. Text-level Tesseract raw OCR vs Gemini names

| Group by | Group | Drugs | Tesseract raw text found [95% CI] | Gemini name correct [95% CI] |
| --- | --- | --- | --- | --- |
| source | mock_digital | 122 | 77.9% [69.7–84.3] | 98.4% [94.2–99.5] |
| source | mock_photo | 17 | 64.7% [41.3–82.7] | 94.1% [73.0–99.0] |
| source | web_photo | 1 | 0.0% [0.0–79.3] | 100.0% [20.7–100.0] |
| source | all | 140 | 75.7% [68.0–82.1] | 97.9% [93.9–99.3] |
| format | F1 | 13 | 100.0% [77.2–100.0] | 92.3% [66.7–98.6] |
| format | F2 | 15 | 100.0% [79.6–100.0] | 93.3% [70.2–98.8] |
| format | F3 | 13 | 92.3% [66.7–98.6] | 100.0% [77.2–100.0] |
| format | F4 | 55 | 63.6% [50.4–75.1] | 100.0% [93.5–100.0] |
| format | F5 | 14 | 71.4% [45.4–88.3] | 92.9% [68.5–98.7] |
| format | F6 | 15 | 86.7% [62.1–96.3] | 100.0% [79.6–100.0] |
| format | F7 | 14 | 57.1% [32.6–78.6] | 100.0% [78.5–100.0] |
| format | web | 1 | 0.0% [0.0–79.3] | 100.0% [20.7–100.0] |

## 6. Digital vs photo (same 13 labels)

| Stage | Method | Drugs | Digital | Photo | Drop (dig - photo) |
| --- | --- | --- | --- | --- | --- |
| raw | Gemini | 17 | 70.6% | 88.2% | -17.6 pp |
| raw | Tesseract (pre-registered) | 17 | 5.9% | 0.0% | +5.9 pp |
| raw | Tesseract (tuned on test labels) [secondary/exploratory] | 17 | 11.8% | 0.0% | +11.8 pp |
| raw | Combined | 17 | 70.6% | 88.2% | -17.6 pp |
| checked | Gemini | 17 | 64.7% | 82.4% | -17.6 pp |
| checked | Tesseract (pre-registered) | 17 | 5.9% | 0.0% | +5.9 pp |
| checked | Tesseract (tuned on test labels) [secondary/exploratory] | 17 | 11.8% | 0.0% | +11.8 pp |
| checked | Combined | 17 | 64.7% | 82.4% | -17.6 pp |

## 7. Breakdowns (raw stage, drug fully correct %)

### By `condition`

| condition | Method | Paired / Drugs | Fully correct [95% CI] | Name wrong | Pills wrong | Slots wrong | Meal wrong |
| --- | --- | --- | --- | --- | --- | --- | --- |
| digital | Gemini | 122 / 122 | 82.8% [75.1–88.5] | 1.6% | 0.0% | 5.7% | 9.0% |
| digital | Tesseract (pre-registered) | 84 / 122 | 7.4% [3.9–13.4] | 19.0% | 0.0% | 10.7% | 1.2% |
| digital | Tesseract (tuned on test labels) [secondary/exploratory] | 103 / 122 | 13.1% [8.2–20.2] | 21.4% | 0.0% | 10.7% | 0.0% |
| digital | Combined | 122 / 122 | 82.8% [75.1–88.5] | 1.6% | 0.0% | 5.7% | 9.0% |
| clear | Gemini | 17 / 17 | 88.2% [65.7–96.7] | 5.9% | 0.0% | 0.0% | 5.9% |
| clear | Tesseract (pre-registered) | 15 / 17 | 0.0% [0.0–18.4] | 60.0% | 0.0% | 6.7% | 0.0% |
| clear | Tesseract (tuned on test labels) [secondary/exploratory] | 12 / 17 | 0.0% [0.0–18.4] | 58.3% | 0.0% | 16.7% | 0.0% |
| clear | Combined | 17 / 17 | 88.2% [65.7–96.7] | 5.9% | 0.0% | 0.0% | 5.9% |
| original | Gemini | 1 / 1 | 100.0% [20.7–100.0] | 0.0% | 0.0% | 0.0% | 0.0% |
| original | Tesseract (pre-registered) | 0 / 1 | 0.0% [0.0–79.3] | — | — | — | — |
| original | Tesseract (tuned on test labels) [secondary/exploratory] | 1 / 1 | 0.0% [0.0–79.3] | 100.0% | 0.0% | 0.0% | 0.0% |
| original | Combined | 1 / 1 | 100.0% [20.7–100.0] | 0.0% | 0.0% | 0.0% | 0.0% |

### By `format`

| format | Method | Paired / Drugs | Fully correct [95% CI] | Name wrong | Pills wrong | Slots wrong | Meal wrong |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F1 | Gemini | 13 / 13 | 76.9% [49.7–91.8] | 7.7% | 0.0% | 0.0% | 15.4% |
| F1 | Tesseract (pre-registered) | 13 / 13 | 69.2% [42.4–87.3] | 7.7% | 0.0% | 0.0% | 0.0% |
| F1 | Tesseract (tuned on test labels) [secondary/exploratory] | 12 / 13 | 69.2% [42.4–87.3] | 8.3% | 0.0% | 0.0% | 0.0% |
| F1 | Combined | 13 / 13 | 76.9% [49.7–91.8] | 7.7% | 0.0% | 0.0% | 15.4% |
| F2 | Gemini | 15 / 15 | 73.3% [48.0–89.1] | 6.7% | 0.0% | 6.7% | 13.3% |
| F2 | Tesseract (pre-registered) | 3 / 15 | 0.0% [0.0–20.4] | 0.0% | 0.0% | 33.3% | 0.0% |
| F2 | Tesseract (tuned on test labels) [secondary/exploratory] | 13 / 15 | 26.7% [10.9–52.0] | 0.0% | 0.0% | 7.7% | 0.0% |
| F2 | Combined | 15 / 15 | 73.3% [48.0–89.1] | 6.7% | 0.0% | 6.7% | 13.3% |
| F3 | Gemini | 13 / 13 | 100.0% [77.2–100.0] | 0.0% | 0.0% | 0.0% | 0.0% |
| F3 | Tesseract (pre-registered) | 1 / 13 | 0.0% [0.0–22.8] | 100.0% | 0.0% | 0.0% | 0.0% |
| F3 | Tesseract (tuned on test labels) [secondary/exploratory] | 13 / 13 | 0.0% [0.0–22.8] | 15.4% | 0.0% | 15.4% | 0.0% |
| F3 | Combined | 13 / 13 | 100.0% [77.2–100.0] | 0.0% | 0.0% | 0.0% | 0.0% |
| F4 | Gemini | 55 / 55 | 83.6% [71.7–91.1] | 0.0% | 0.0% | 7.3% | 7.3% |
| F4 | Tesseract (pre-registered) | 45 / 55 | 0.0% [0.0–6.5] | 35.6% | 0.0% | 15.6% | 2.2% |
| F4 | Tesseract (tuned on test labels) [secondary/exploratory] | 45 / 55 | 1.8% [0.3–9.6] | 28.9% | 0.0% | 11.1% | 0.0% |
| F4 | Combined | 55 / 55 | 83.6% [71.7–91.1] | 0.0% | 0.0% | 7.3% | 7.3% |
| F5 | Gemini | 14 / 14 | 85.7% [60.1–96.0] | 7.1% | 0.0% | 7.1% | 0.0% |
| F5 | Tesseract (pre-registered) | 14 / 14 | 0.0% [0.0–21.5] | 28.6% | 0.0% | 0.0% | 0.0% |
| F5 | Tesseract (tuned on test labels) [secondary/exploratory] | 11 / 14 | 0.0% [0.0–21.5] | 18.2% | 0.0% | 27.3% | 0.0% |
| F5 | Combined | 14 / 14 | 85.7% [60.1–96.0] | 7.1% | 0.0% | 7.1% | 0.0% |
| F6 | Gemini | 15 / 15 | 93.3% [70.2–98.8] | 0.0% | 0.0% | 0.0% | 6.7% |
| F6 | Tesseract (pre-registered) | 14 / 15 | 0.0% [0.0–20.4] | 14.3% | 0.0% | 14.3% | 0.0% |
| F6 | Tesseract (tuned on test labels) [secondary/exploratory] | 9 / 15 | 6.7% [1.2–29.8] | 77.8% | 0.0% | 11.1% | 0.0% |
| F6 | Combined | 15 / 15 | 93.3% [70.2–98.8] | 0.0% | 0.0% | 0.0% | 6.7% |
| F7 | Gemini | 14 / 14 | 71.4% [45.4–88.3] | 0.0% | 0.0% | 7.1% | 21.4% |
| F7 | Tesseract (pre-registered) | 9 / 14 | 0.0% [0.0–21.5] | 11.1% | 0.0% | 0.0% | 0.0% |
| F7 | Tesseract (tuned on test labels) [secondary/exploratory] | 12 / 14 | 7.1% [1.3–31.5] | 33.3% | 0.0% | 8.3% | 0.0% |
| F7 | Combined | 14 / 14 | 71.4% [45.4–88.3] | 0.0% | 0.0% | 7.1% | 21.4% |

### By `direction_type`

| direction_type | Method | Paired / Drugs | Fully correct [95% CI] | Name wrong | Pills wrong | Slots wrong | Meal wrong |
| --- | --- | --- | --- | --- | --- | --- | --- |
| explicit | Gemini | 49 / 49 | 95.9% [86.3–98.9] | 2.0% | 0.0% | 0.0% | 2.0% |
| explicit | Tesseract (pre-registered) | 36 / 49 | 8.2% [3.2–19.2] | 30.6% | 0.0% | 19.4% | 0.0% |
| explicit | Tesseract (tuned on test labels) [secondary/exploratory] | 39 / 49 | 8.2% [3.2–19.2] | 25.6% | 0.0% | 20.5% | 0.0% |
| explicit | Combined | 49 / 49 | 95.9% [86.3–98.9] | 2.0% | 0.0% | 0.0% | 2.0% |
| three_meals | Gemini | 20 / 20 | 100.0% [83.9–100.0] | 0.0% | 0.0% | 0.0% | 0.0% |
| three_meals | Tesseract (pre-registered) | 15 / 20 | 0.0% [0.0–16.1] | 6.7% | 0.0% | 0.0% | 0.0% |
| three_meals | Tesseract (tuned on test labels) [secondary/exploratory] | 18 / 20 | 10.0% [2.8–30.1] | 16.7% | 0.0% | 0.0% | 0.0% |
| three_meals | Combined | 20 / 20 | 100.0% [83.9–100.0] | 0.0% | 0.0% | 0.0% | 0.0% |
| freq_only | Gemini | 21 / 21 | 66.7% [45.4–82.8] | 0.0% | 0.0% | 33.3% | 0.0% |
| freq_only | Tesseract (pre-registered) | 13 / 21 | 4.8% [0.8–22.7] | 23.1% | 0.0% | 0.0% | 0.0% |
| freq_only | Tesseract (tuned on test labels) [secondary/exploratory] | 17 / 21 | 14.3% [5.0–34.6] | 29.4% | 0.0% | 0.0% | 0.0% |
| freq_only | Combined | 21 / 21 | 66.7% [45.4–82.8] | 0.0% | 0.0% | 33.3% | 0.0% |
| half | Gemini | 13 / 13 | 92.3% [66.7–98.6] | 7.7% | 0.0% | 0.0% | 0.0% |
| half | Tesseract (pre-registered) | 11 / 13 | 7.7% [1.4–33.3] | 18.2% | 0.0% | 9.1% | 0.0% |
| half | Tesseract (tuned on test labels) [secondary/exploratory] | 13 / 13 | 15.4% [4.3–42.2] | 23.1% | 0.0% | 15.4% | 0.0% |
| half | Combined | 13 / 13 | 92.3% [66.7–98.6] | 7.7% | 0.0% | 0.0% | 0.0% |
| prn | Gemini | 11 / 11 | 72.7% [43.4–90.3] | 9.1% | 0.0% | 0.0% | 18.2% |
| prn | Tesseract (pre-registered) | 8 / 11 | 9.1% [1.6–37.7] | 50.0% | 0.0% | 0.0% | 0.0% |
| prn | Tesseract (tuned on test labels) [secondary/exploratory] | 8 / 11 | 18.2% [5.1–47.7] | 37.5% | 0.0% | 0.0% | 0.0% |
| prn | Combined | 11 / 11 | 72.7% [43.4–90.3] | 9.1% | 0.0% | 0.0% | 18.2% |
| no_meal | Gemini | 25 / 25 | 60.0% [40.7–76.6] | 0.0% | 0.0% | 0.0% | 36.0% |
| no_meal | Tesseract (pre-registered) | 16 / 25 | 8.0% [2.2–25.0] | 25.0% | 0.0% | 12.5% | 6.2% |
| no_meal | Tesseract (tuned on test labels) [secondary/exploratory] | 20 / 25 | 12.0% [4.2–30.0] | 25.0% | 0.0% | 15.0% | 0.0% |
| no_meal | Combined | 25 / 25 | 60.0% [40.7–76.6] | 0.0% | 0.0% | 0.0% | 36.0% |

### By `time_style`

| time_style | Method | Paired / Drugs | Fully correct [95% CI] | Name wrong | Pills wrong | Slots wrong | Meal wrong |
| --- | --- | --- | --- | --- | --- | --- | --- |
| text | Gemini | 10 / 10 | 80.0% [49.0–94.3] | 10.0% | 0.0% | 10.0% | 0.0% |
| text | Tesseract (pre-registered) | 6 / 10 | 0.0% [0.0–27.8] | 33.3% | 0.0% | 0.0% | 0.0% |
| text | Tesseract (tuned on test labels) [secondary/exploratory] | 7 / 10 | 0.0% [0.0–27.8] | 42.9% | 0.0% | 14.3% | 0.0% |
| text | Combined | 10 / 10 | 80.0% [49.0–94.3] | 10.0% | 0.0% | 10.0% | 0.0% |
| symbols | Gemini | 9 / 9 | 88.9% [56.5–98.0] | 0.0% | 0.0% | 0.0% | 11.1% |
| symbols | Tesseract (pre-registered) | 9 / 9 | 0.0% [0.0–29.9] | 11.1% | 0.0% | 0.0% | 0.0% |
| symbols | Tesseract (tuned on test labels) [secondary/exploratory] | 9 / 9 | 0.0% [0.0–29.9] | 11.1% | 0.0% | 0.0% | 0.0% |
| symbols | Combined | 9 / 9 | 88.9% [56.5–98.0] | 0.0% | 0.0% | 0.0% | 11.1% |
| both | Gemini | 9 / 9 | 66.7% [35.4–87.9] | 0.0% | 0.0% | 11.1% | 22.2% |
| both | Tesseract (pre-registered) | 8 / 9 | 0.0% [0.0–29.9] | 25.0% | 0.0% | 0.0% | 0.0% |
| both | Tesseract (tuned on test labels) [secondary/exploratory] | 7 / 9 | 11.1% [2.0–43.5] | 28.6% | 0.0% | 42.9% | 0.0% |
| both | Combined | 9 / 9 | 66.7% [35.4–87.9] | 0.0% | 0.0% | 11.1% | 22.2% |

## 8. Processing time (seconds per image)

| Source | Method | n | Median (s) | P90 (s) | Mean (s) | Min (s) | Max (s) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mock_digital | Gemini | 84 | 2.13 | 3.01 | 2.31 | 1.66 | 3.92 |
| mock_digital | Tesseract (pre-registered) | 84 | 3.81 | 5.55 | 4.12 | 2.76 | 8.03 |
| mock_digital | Tesseract (tuned on test labels) [secondary/exploratory] | 84 | 3.81 | 5.56 | 4.12 | 2.76 | 8.04 |
| mock_digital | Combined | 84 | 6.42 | 8.88 | 5.41 | 1.66 | 11.02 |
| mock_photo | Gemini | 13 | 2.41 | 3.07 | 2.45 | 1.81 | 3.25 |
| mock_photo | Tesseract (pre-registered) | 13 | 3.45 | 4.95 | 3.65 | 2.24 | 5.30 |
| mock_photo | Tesseract (tuned on test labels) [secondary/exploratory] | 13 | 3.45 | 4.95 | 3.65 | 2.24 | 5.30 |
| mock_photo | Combined | 13 | 5.92 | 8.83 | 5.38 | 2.26 | 10.44 |
| web_photo | Gemini | 1 | 2.31 | 2.31 | 2.31 | 2.31 | 2.31 |
| web_photo | Tesseract (pre-registered) | 1 | 5.86 | 5.86 | 5.86 | 5.86 | 5.86 |
| web_photo | Tesseract (tuned on test labels) [secondary/exploratory] | 1 | 5.86 | 5.86 | 5.86 | 5.86 | 5.86 |
| web_photo | Combined | 1 | 9.20 | 9.20 | 9.20 | 9.20 | 9.20 |
| all | Gemini | 98 | 2.21 | 3.04 | 2.33 | 1.66 | 3.92 |
| all | Tesseract (pre-registered) | 98 | 3.80 | 5.51 | 4.07 | 2.24 | 8.03 |
| all | Tesseract (tuned on test labels) [secondary/exploratory] | 98 | 3.80 | 5.51 | 4.07 | 2.24 | 8.04 |
| all | Combined | 98 | 6.36 | 8.99 | 5.44 | 1.66 | 11.02 |

## 9. Figures and sample results

| Figure | File |
| --- | --- |
| (a) Per-field outcomes (raw) | [fields_raw.png](figures/fields_raw.png) |
| (a) Per-field outcomes (checked) | [fields_checked.png](figures/fields_checked.png) |
| (b) Processing time (log y) | [time.png](figures/time.png) |
| (c) By condition | [by_condition.png](figures/by_condition.png) |
| (d) By direction type | [by_direction_type.png](figures/by_direction_type.png) |
| (e) By format | [by_format.png](figures/by_format.png) |
| (f) Text-level names | [text_level.png](figures/text_level.png) |

Empty sample categories: `A, D, F`.

| Categories | Source | Image | Sample card |
| --- | --- | --- | --- |
| B | mock_photo | photos/F1_03__clear.png | [B_F1_03__clear.png](figures/samples/B_F1_03__clear.png) |
| B | mock_photo | photos/F2_01__clear.png | [B_F2_01__clear.png](figures/samples/B_F2_01__clear.png) |
| C | mock_photo | photos/F5_02__clear.png | [C_F5_02__clear.png](figures/samples/C_F5_02__clear.png) |
| C | mock_photo | photos/F7_06__clear.png | [C_F7_06__clear.png](figures/samples/C_F7_06__clear.png) |
| E | web_photo | photos/W7__original.png | [E_W7__original.png](figures/samples/E_W7__original.png) |
| G | mock_photo | photos/F5_05__clear.png | [G_F5_05__clear.png](figures/samples/G_F5_05__clear.png) |

## 10. Primary test, secondary tuned comparison, fresh-label check, and sensitivity checks

### Primary test (`mock_digital`, `raw` stage)

| Comparison | n | Gemini | Other | b (Gem only) | c (Other only) | p (McNemar) | p (Holm) | Diff % [95% CI] | Decision |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Gemini vs Tesseract (pre-registered) | 122 | 82.8% | 7.4% | 95 | 3 | 9.9e-25 | 9.9e-25 | +75.4 [65.8, 83.8] | better |

### Secondary / exploratory comparison (`mock_digital`, `raw` stage — tuned on digital test labels)

| Comparison | n | Gemini | Other | b (Gem only) | c (Other only) | p (McNemar) | p (Holm) | Diff % [95% CI] | Decision |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Gemini vs Tesseract (tuned on test labels) | 122 | 82.8% | 13.1% | 90 | 5 | 3.09e-21 | 3.09e-21 | +69.7 [58.8, 79.1] | better (exploratory) |

### Fresh-label check (seed 2027, `name_en_overlap = 0`, 84 fresh vs 84 test digital labels)

| Method | Fresh (img/drugs) | Fresh fully correct [95% CI] | Fresh fields N/P/S/M | Test (img/drugs) | Test fully correct [95% CI] | Test fields N/P/S/M | name_en overlap |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Tesseract (pre-registered) | 84 / 118 | 7.6% [4.1–13.9] | 83.8 / 18.8 / 31.2 / 60.0% | 84 / 122 | 7.4% [3.9–13.4] | 81.0 / 23.8 / 32.1 / 56.0% | 0 |
| Tesseract (tuned on test labels) [secondary/exploratory] | 84 / 118 | 9.3% [5.3–15.9] | 78.2 / 32.7 / 56.4 / 60.4% | 84 / 122 | 13.1% [8.2–20.2] | 78.6 / 39.8 / 59.2 / 65.0% | 0 |

### Sensitivity checks (`mock_digital`)

| Check | Comparison | n | Gemini | Other | b (Gem only) | c (Other only) | p (McNemar) | p (Holm) | Diff % [95% CI] | Decision |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| no_three_meals | Gemini vs Tesseract (pre-registered) | 103 | 79.6% | 8.7% | 76 | 3 | 2.72e-19 | 2.72e-19 | +70.9 [59.8, 80.6] | better |
| single_drug_only | Gemini vs Tesseract (pre-registered) | 72 | 83.3% | 12.5% | 54 | 3 | 4.29e-13 | 4.29e-13 | +70.8 [58.3, 81.9] | better |
| checked_stage | Gemini vs Tesseract (pre-registered) | 122 | 78.7% | 7.4% | 90 | 3 | 2.71e-23 | 2.71e-23 | +71.3 [61.2, 80.2] | better |
| pair_threshold_40 | Gemini vs Tesseract (pre-registered) | 122 | 82.8% | 7.4% | 95 | 3 | 9.9e-25 | 9.9e-25 | +75.4 [65.8, 83.8] | better |
| pair_threshold_60 | Gemini vs Tesseract (pre-registered) | 122 | 82.8% | 7.4% | 95 | 3 | 9.9e-25 | 9.9e-25 | +75.4 [65.8, 83.8] | better |
| meal_none_as_blank | Gemini vs Tesseract (pre-registered) | 122 | 91.8% | 7.4% | 104 | 1 | 5.23e-30 | 5.23e-30 | +84.4 [76.6, 90.8] | better |
| gemini_r2 | Gemini r2 vs Tesseract (pre-registered) | 18 | 72.2% | 11.1% | 11 | 0 | 0.000977 | 0.000977 | +61.1 [42.3, 85.7] | better |
| gemini_r3 | Gemini r3 vs Tesseract (pre-registered) | 17 | 88.2% | 5.9% | 14 | 0 | 0.000122 | 0.000122 | +82.4 [53.8, 100.0] | better |

## 11. Gemini consistency (3 repeats on 26 paired digital/photo images)

| Source | Images | GT drugs | All 3 paired | Identical across 3 runs [95% CI] | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mock_digital | 13 | 17 | 17 | 70.6% [46.9–86.7] | 70.6% | 70.6% | 88.2% |
| mock_photo | 13 | 17 | 17 | 76.5% [52.7–90.4] | 88.2% | 82.4% | 82.4% |
| all | 26 | 34 | 34 | 73.5% [56.9–85.4] | 79.4% | 76.5% | 85.3% |

## 12. Tokens, cost, and privacy

| Source | Images | Prompt tokens (mean/med) | Output tokens (mean/med) | Thoughts (mean/med) | Total tokens (mean/med) |
| --- | --- | --- | --- | --- | --- |
| mock_digital | 84 | 1547.0 / 1550.0 | 210.1 / 153.5 | — / — | 1757.1 / 1699.0 |
| mock_photo | 13 | 1532.3 / 1525.0 | 189.2 / 145.0 | — / — | 1721.5 / 1687.0 |
| web_photo | 1 | 1525.0 / 1525.0 | 137.0 / 137.0 | — / — | 1662.0 / 1662.0 |
| all | 98 | 1544.8 / 1549.5 | 206.6 / 151.5 | — / — | 1751.4 / 1697.0 |

Cost: **$0 on the free plan; daily limits apply**.

| Method | Privacy / data handling |
| --- | --- |
| Gemini (Unpaid / free plan) | Image sent to Google's cloud API; on the free plan Google may use inputs to improve products, human reviewers may read them, and terms state not to submit sensitive, confidential, or personal information (source: https://aistudio.google.com/docs/terms, effective 2026-03-23). |
| Tesseract | Processed locally on the device; no image data leaves the device. |

## 13. Consensus audit

Total consensus-audit cases (Gemini + Combined agreed on an answer differing from GT): **5**.

| Image | Source | Label ID | Drug # | Field | GT value | Agreed prediction | Methods |
| --- | --- | --- | --- | --- | --- | --- | --- |
| mock_labels/F2_05.png | mock_digital | F2_05 | 1 | name | 顛痛停膠囊劑75毫克 \| Pregabalina Kern Pharma 75mg Capsule | 顚痛停 劑 | combined;gemini |
| mock_labels/F4_03.png | mock_digital | F4_03 | 3 | meal |  | none | combined;gemini |
| mock_labels/F4_07.png | mock_digital | F4_07 | 4 | slots |  | morning | combined;gemini |
| mock_labels/F4_09.png | mock_digital | F4_09 | 4 | slots |  | morning | combined;gemini |
| mock_labels/F7_06.png | mock_digital | F7_06 | 1 | meal |  | none | combined;gemini |
