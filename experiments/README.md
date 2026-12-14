# Experiments: Gemini vs Tesseract for reading medicine-bag labels

## 1. What this is

This folder evaluates three medicine-bag reading configurations in the app's photo reader. The experiment ran on `LINE-Yao` (left unmodified at commit `042ad20`). That code now lives in `LINE-Yao/`, and its reading logic (`f1_prepare`) is unchanged: the only differences are one blank line and a Linux-only low CPU priority for OCR across **98 test images (140 drugs)**:

- **Gemini**: Gemini vision-language model (`f1_prepare.vlm`) reading the image directly.
- **Tesseract (tuned)**: Tesseract raw OCR text + layout-free rule extractor tuned on the digital test labels (3 rounds).
- **Combined**: What the app does in production — Gemini first, then Tesseract gap-filling or full fallback.

**Headline result:** On 84 digital mock labels reproducing 7 real Taiwanese bag layouts (122 drugs), **Gemini** achieved **82.8 %** [75.1–88.5] drugs fully correct vs **13.1 %** [8.2–20.2] for **Tesseract (tuned)** (+69.7 percentage points [58.8–79.1], exact McNemar p < 0.001; tuned rules dropped to 9.3 % on 84 fresh labels). Combined matched Gemini on every image (82.8 %). See [EXPERIMENT.md](EXPERIMENT.md) for the full write-up and slide numbers.

## 2. Which document to read

| Document | Purpose |
|---|---|
| [README.md](README.md) | Start here: folder map, run order, glossary, setup |
| [EXPERIMENT.md](EXPERIMENT.md) | Presentation document: method, setup, results, and limitations for slides |
| [docs/STUDY_DESIGN.md](docs/STUDY_DESIGN.md) | Pre-registered experimental design, hypotheses, sample size, and statistical plan |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Numbered log of every design decision and post-freeze deviation (#1–#33) |
| [docs/GROUND_TRUTH_RULES.md](docs/GROUND_TRUTH_RULES.md) | Rules for what counts as printed ground truth |
| [results/RESULTS.md](results/RESULTS.md) | Complete auto-generated Markdown tables and links to figures |

## 3. Folder map

```
experiments/
├── README.md                  start here: what, folder map, run order, glossary
├── EXPERIMENT.md              presentation document (method, setup, results)
├── config.json                settings: Gemini model, seed, matching & time thresholds
├── docs/                      STUDY_DESIGN.md, DECISIONS.md, GROUND_TRUTH_RULES.md
├── src/                       all 13 Python scripts (run from experiments/)
├── tests/                     unit tests (pytest)
├── data/
│   ├── ground_truth.csv       combined test set answer key (98 images, 140 rows)
│   ├── mock_labels/           84 digital PNGs, print_A4.pdf, print_batch01.csv, mock_ground_truth.csv, groups.csv
│   ├── web_candidates/        SOURCES.md & web_ground_truth.csv (sample PDFs/images ignored: no redistribution license)
│   ├── photos/                13 photos of printed mock labels + W7 (in Git, added by name; the original multi-page PDF is not)
│   └── fresh_labels/          84 fresh labels for generalisation check (not in Git: regenerable from --seed 2027)
├── results/                   summary CSVs, RESULTS.md, environment.json, figures/
│   ├── figures/               7 overview PNG charts
│   ├── figures/samples/       6 sample comparison cards (photo + answer table per method)
│   └── raw/                   per-image JSON outputs per method (answers, OCR text, tokens, timing)
└── archive/
    ├── ANNOTATION_GUIDE.md    archived photo protocol (superseded)
    └── prototypes/            early format prototypes + ignored samples/ folder
```

## 4. Run order

Run these commands **from inside `experiments/`** using `..\LINE-Yao\.venv\Scripts\python.exe src\<name>.py`:

| Command | Reads | Writes | Calls Gemini? |
|---|---|---|---|
| `..\LINE-Yao\.venv\Scripts\python.exe src\generate_labels.py` | `config.json`, `tfda_lookup.json` | `data/mock_labels/*` (84 PNGs, PDF, CSVs) | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\build_ground_truth.py` | `data/mock_labels/`, `data/photos/`, `data/web_candidates/` | `data/ground_truth.csv` | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\check_ground_truth.py` | `data/ground_truth.csv`, `data/` images | *(validates; prints `OK: ...`)* | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\run_eval.py --methods gemini` | `data/ground_truth.csv`, images | `results/raw/gemini/*.json`, `results/environment.json` | **Yes** |
| `..\LINE-Yao\.venv\Scripts\python.exe src\run_eval.py --methods tesseract` | `data/ground_truth.csv`, images | `results/raw/tesseract/*.json` (raw OCR text only) | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\run_eval.py --methods gemini --subset consistency --run-tag r2` | `data/ground_truth.csv`, 26 images | `results/raw/gemini_r2/*.json` | **Yes** |
| `..\LINE-Yao\.venv\Scripts\python.exe src\run_eval.py --methods gemini --subset consistency --run-tag r3` | `data/ground_truth.csv`, 26 images | `results/raw/gemini_r3/*.json` | **Yes** |
| `..\LINE-Yao\.venv\Scripts\python.exe src\run_baseline.py` | `results/raw/tesseract/*.json` | `results/raw/tesseract_base/*.json` | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\run_tuned.py` | `results/raw/tesseract/*.json` | `results/raw/tesseract_tuned/*.json` | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\run_combined.py` | `results/raw/gemini/*.json`, images | `results/raw/combined/*.json` | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\score.py` | `data/ground_truth.csv`, `results/raw/` | `results/*.csv` | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\figures.py` | `results/*.csv`, `results/raw/` | `results/figures/*.png`, `results/figures/samples/` | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\make_report.py` | `results/*.csv`, `results/environment.json`, `data/ground_truth.csv` | `results/RESULTS.md` | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\generate_labels.py --seed 2027 --out-dir data/fresh_labels --exclude-gt data/mock_labels/mock_ground_truth.csv` | `config.json`, `tfda_lookup.json`, test answer key | `data/fresh_labels/*` | No |
| `..\LINE-Yao\.venv\Scripts\python.exe src\check_fresh.py` | `data/fresh_labels/`, `data/ground_truth.csv`, `results/raw/` | `results/raw/fresh_tesseract/`, `results/fresh_check.csv` | No |

Run `check_fresh.py` only once, after the tuned rules are frozen (decision #31). If Gemini stops with a temporary error or a daily limit, re-run the same command: finished images are skipped.

## 5. Glossary

- **Method IDs → display names:**
  - `gemini` → **Gemini**
  - `tesseract_tuned` → **Tesseract (tuned)** (rules tuned on the digital test labels)
  - `combined` → **Combined**
  - `tesseract_base` → **Tesseract (pre-registered)** (untuned baseline rules; footnote comparator and fresh-label check only)
  - `tesseract` → raw Tesseract OCR text only (timed 3×, no rules scored; Sam's layout parser was removed by deviation #29)
  - `gemini_r2`, `gemini_r3` → Gemini repeat runs 2 and 3 on the 26-image consistency subset
- **Sources (`source`):**
  - `mock_digital` — 84 generated PNG labels (122 drugs)
  - `mock_photo` — 13 printed & photographed mock labels (17 drugs; extracted from the shared PDF, rotated upright)
  - `web_photo` — 1 real phone photo of a clinic bag (`W7`, 1 drug)
- **Conditions (`condition`):** `digital` (direct generator PNG), `clear` (room-light phone photo), `original` (real bag `W7` unchanged).

## 6. Setup (Windows, PowerShell)

1. Create the Python environment in `LINE-Yao`:
   ```powershell
   cd LINE-Yao
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt pandas matplotlib pytest
   ```
2. Install Tesseract OCR 5 (UB Mannheim build) with the `chi_tra` and `eng` language data.
3. Copy `LINE-Yao\.env.example` to `.env` and set:
   - `GEMINI_API_KEY` (your own key, never shared or committed);
   - `TESSERACT_PATH` (full path to `tesseract.exe`).

   Do not set `VLM=fixture`. The same `.env` also holds the bot's LINE credentials. The experiments only use the two settings above.
4. To verify the code layout from the repo root (or `experiments\`):
   ```powershell
   LINE-Yao\.venv\Scripts\python.exe -m pytest experiments/tests -q
   ```

## 7. Privacy

- Keep the generated images and photos within the team, and don't post them. They show real institution names, even though every value on them is synthetic.
- Turn off location tagging on the phone camera before taking any test photos.
- Never commit `.env` or API keys.
- Note on the Gemini free plan: images sent to Google's free-tier API may be used to improve products and read by human reviewers ([Gemini API Additional Terms of Service](https://aistudio.google.com/docs/terms), effective 2026-03-23); never submit real patient bags to the unpaid service.
