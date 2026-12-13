# Experiments: Gemini vs Tesseract for reading medicine bags

This folder evaluates the two photo readers in `LINE-Yao`:

| Method | What runs |
|---|---|
| `gemini` | Gemini vision-language model (`f1_prepare.vlm`) |
| `tesseract` | Tesseract OCR + the app's rule parser (`f1_prepare.ocr_fallback`) |
| `combined` | What the app really does: Gemini first, Tesseract to fill gaps or as a fallback |

All three are run on the same labelled test images. The results are the Accuracy, Time and Sample Results for the Computer Vision course report.

Nothing in `LINE-Yao/` is changed. The scripts import its code as it is.

## What each reader returns

One list of drugs per image. Each drug has:
- `name`: which pill;
- `pills_per_dose`, `slots` (morning / noon / evening / bedtime) and `meal` (before / after / none): its schedule;
- `color`, `shape`, `instructions`, `reader_flags`: extra information, not graded.

A value that is not printed on the bag must come back as `null`.

## Test data

**Mock labels.** 84 synthetic labels: 7 formats × 12, IDs `F1_01` … `F7_12`. Each format copies the layout of a public sample medicine bag:

| Format | Layout of | Drugs per label |
|---|---|---|
| F1 | Taipei Veterans General Hospital | 1 |
| F2 | TFDA education example | 1 |
| F3 | Hospital continuous form (平安醫院 example) | 1 |
| F4 | ENT clinic table | 3–5 |
| F5 | Ton-Yen General Hospital (pictogram row) | 1 |
| F6 | Cardinal Tien Hospital | 1 |
| F7 | Clinic checkbox bag (pictogram row) | 1 |

- **Drug names** come from the TFDA lookup in `LINE-Yao/f1_prepare/data/tfda_lookup.json`.
- **All patient, dose and contact data are synthetic.** People, addresses and phone numbers are masked (ＯＯ).
- **Every label carries a red `MOCK LABEL – FOR TESTING ONLY` footer.**
- **Same seed, same files.** The labels are fully reproducible from the seed in `config.json`.

**Real samples.** W1–W7 are public sample bags plus one real photo. Their answers are in `data/web_candidates/web_ground_truth.csv`.

**Ground truth: only what is printed counts.**
- A field that is not printed stays blank (the reader should return `null`).
- "每日三次" with no times gives blank slots.
- Meal-anchored phrases count as times (每日三餐 → morning, noon, evening).
- Fractions (半粒, 0.5) give blank `pills_per_dose`.
- A ticked pictogram box counts as printed; an unticked one never does.

**Photo file names** carry the image ID and the condition: `<id>__<condition>.jpg`, e.g. `F3_07__tilted.jpg`. The conditions are `clear`, `tilted`, `low_light`, `glare`, `creased`, `blurry`, plus `digital` for the generated PNGs and `original` for a real photo used as it is.

## Folder layout

```
experiments/
├── config.json                 settings: Gemini model, seed, thresholds
├── common.py                   shared paths, .env loading, Wilson interval
├── generate_labels.py          makes the mock labels, print PDF and answers
├── build_ground_truth.py       combines all images into data/ground_truth.csv
├── check_ground_truth.py       validates ground_truth.csv (exits 1 on any problem)
├── prototypes/proto_formats.py the label designs (generate_labels.py copies them)
└── data/
    ├── ground_truth.csv        one row per drug per image
    ├── web_candidates/web_ground_truth.csv
    ├── mock_labels/            generated PNGs, print_A4.pdf, CSVs   (not in Git)
    └── photos/                 test photos                          (not in Git)
```

Images, PDFs and raw results are kept out of Git (see `.gitignore`). The mock labels show real institution names and can be regenerated at any time.

## Setup (Windows, PowerShell)

1. Create the Python environment in `LINE-Yao`:
   ```powershell
   cd LINE-Yao
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt pandas matplotlib pytest
   ```
2. Install Tesseract OCR 5 (UB Mannheim build) with the `chi_tra` and `eng` language data.
3. Copy `LINE-Yao/.env.example` to `.env` and set:
   - `GEMINI_API_KEY` (your own key, never shared or committed);
   - `TESSERACT_PATH` (full path to `tesseract.exe`).

   Do not set `VLM=fixture`. The same `.env` also holds the bot's LINE credentials. The experiments only use the two settings above.

## How to run

From the repository root:

```powershell
$py = "LINE-Yao\.venv\Scripts\python.exe"
& $py experiments\generate_labels.py       # 84 labels, print_A4.pdf, mock_ground_truth.csv, groups.csv
& $py experiments\build_ground_truth.py    # data/ground_truth.csv from labels + photos
& $py experiments\check_ground_truth.py    # must print "OK: ..."
```

Planned next scripts:

| Script | Does |
|---|---|
| `run_eval.py` | Runs Gemini and Tesseract on every image and saves one JSON per image per method |
| `run_combined.py` | Rebuilds the combined method offline |
| `score.py` | Accuracy (correct / abstain / wrong per field), 95 % Wilson intervals and breakdowns |
| `figures.py` | Charts and sample-result images |
| `make_report.py` | Results tables |

## Privacy

- Keep the generated images and photos within the team, and don't post them. They show real institution names, even though every value on them is synthetic.
- Turn off location tagging on the phone camera before taking any test photos.
- Never commit `.env` or API keys.
