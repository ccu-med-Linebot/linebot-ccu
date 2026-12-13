# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository layout

LINE-Yao (來吃藥) is a LINE bot demo: a caregiver photographs a medicine bag, the label is read into a schedule, the caregiver reviews and approves it, and the paired patient gets LINE reminders. If the patient doesn't confirm in time, the caregiver gets an alert.

The repo has two top-level folders:

- `LINE-Yao/` is the app ("Pairing v2"), with multi-family chat pairing. The earlier single-pair handoff copy, `Sam_Function1_LINE_Bot/`, has been removed and survives only in Git history.
- `experiments/` is the Gemini vs Tesseract label-reading evaluation for a Computer Vision course report. It imports the reader code from `LINE-Yao/`: `experiments/common.py` puts that folder on `sys.path` and loads its `.env`. Changes to `LINE-Yao/f1_prepare/` therefore change the evaluation results. See `experiments/README.md` for ground-truth rules and planned scripts.

`LINE-Yao/` is self-contained, and its modules import each other at the top level (`import line_bot`, `from contract.schema import ...`). Run every app command from inside that folder.

## Commands

Python 3.11+. The target platform is Windows (the `.cmd`/`.ps1` launchers, and the README uses `.venv\Scripts\python.exe`). On Linux/WSL, use `.venv/bin/python` instead.

```bash
cd LINE-Yao
python -m venv .venv && .venv/bin/python -m pip install -r requirements.txt pytest
cp .env.example .env          # then fill in credentials

# Tests: use `python -m pytest` so the folder is on sys.path (tests import line_bot etc.)
.venv/bin/python -m pytest -q contract f1_prepare/tests/test_line_intake.py f1_prepare/tests/test_line_families.py
.venv/bin/python -m pytest -q f1_prepare/tests/test_line_families.py::test_invites_expire_and_are_single_use

# LINE bot (webhook at /line/webhook on port 8001; needs a public HTTPS tunnel for LINE)
.venv/bin/python -m uvicorn line_bot:app --port 8001 --no-access-log
# Windows one-click: START-LINE-BOT.cmd runs start_line_bot.py (starts uvicorn, a Cloudflare quick
# tunnel, and registers/verifies the webhook with LINE). STOP-LINE-BOT.cmd drops .localdb/line-stop.request.

# Standalone label reader + Function 1 API (http://127.0.0.1:8000/api/label-reader, /docs)
.venv/bin/python -m uvicorn f1_app:app --port 8000

# Read one photo from the CLI
.venv/bin/python -m f1_prepare.vlm path/to/photo.jpg
```

Experiments run from the repo root with the `LINE-Yao` venv (which also needs `pandas matplotlib`): `generate_labels.py` → `build_ground_truth.py` → `check_ground_truth.py` (which must print `OK: ...`). Mock labels are reproducible from the seed in `experiments/config.json`.

There is no linter or formatter configured.

## Architecture

### Label reading (`f1_prepare/`, "Function 1")
`vlm.extract_drugs(image)` is the single entry point that both the HTTP API (`f1_prepare/api.py`) and the LINE intake use:
1. With `VLM=fixture`, it returns the canned `data/demo_extraction.json` ("demo" mode).
2. Otherwise it tries Gemini first. It walks a model chain (`GEMINI_MODELS`, comma-separated, or `GEMINI_MODEL` plus defaults) and skips models that are rate-limited or out of quota. `quota.py` keeps per-model cooldowns and a result cache. Usable Gemini output goes through `supplement.fill_gaps`, which uses OCR to fill missing fields.
3. If Gemini is unavailable, fails, or returns unusable fields, it falls back to Tesseract (`ocr_fallback.read_ocr`, which needs `chi_tra`+`eng`, and `TESSERACT_PATH` if Tesseract isn't on PATH). The rule parser handles Chinese dosing phrases. `LayoutReview` means "OCR text found but couldn't be parsed" (the API returns 422 with the OCR text).

`prepare.draft()` turns `RawDrug`s into an unapproved `Schedule` and matches names against the TFDA lookup (`tfda.py`, `names.py`, `data/tfda_lookup.json`). `prepare.approve()` validates the caregiver's edits. In the team web path it also requires a detector pill class. The LINE path doesn't.

### Shared contract (`contract/schema.py`)
These are Pydantic models (`Schedule`, `Drug`, `CheckResult`) shared with the F2 (remind/check) team. Its docstring says both teams import it and **neither changes it alone**. Slots are `morning|noon|evening|bedtime`, and meal is `before|after|none`.

### LINE bot (`LINE-Yao/line_bot.py` and friends)
- `line_families.Families` manages the global SQLite `.localdb/line_families.sqlite3`. It handles family membership (one caregiver + at most one patient per family) and single-use invite codes: 10 hex chars, stored hashed, valid for 15 minutes.
- Each family gets a lazily built **session** (`line_bot.session`) that holds a `Bot` and a `CaregiverIntake`. Each `Bot` has its own SQLite file `.localdb/line_family_<id>.sqlite3` with the doses, pill photos, languages and patient-update tables. `CaregiverIntake` stores its draft/active schedule and conversation "mode" in that same DB (table `line_intake`).
- `webhook()` verifies the `x-line-signature` HMAC, then routes each event by membership and role. Unpaired users go through `/caregiver`, `/patient`, or a pasted invite code. Caregiver events go to `CaregiverIntake.handle` (`line_intake.py`), whose guided field editing is in `line_editor.py`. Patient events go to the patient menu. Postbacks go to `Bot.confirm` (the "Taken" button). Replies are sent as background tasks.
- The `lifespan` loop calls `Bot.tick(now)` for every session every 5 s in Taipei time (UTC+8). It sends due reminders (each slot/date once), then sends caregiver alerts after `LINE_ALERT_MINUTES`. `LINE_TEST_ONLY=1` turns off clock reminders, and the patient triggers reminders with `/test` instead.
- Pill/label photos are served from `/line/photos/...` with HMAC-signed, expiring URLs. LINE fetches them, so previews only work while the tunnel is up.
- Drafts are capped at 3 medicines (`MAX_MEDICINES`). Removed drug IDs are never reused, because older Flex cards may still reference them.
- `line_menu.py` has the Flex-message helpers (`card`, `text_line`, `message_action`) and the caregiver rich menu (`caregiver-menu.png`).
- `LINE_IMPORT_LEGACY=1` (with `LINE_PATIENT_USER_ID`, `LINE_CAREGIVER_USER_ID` and `LINE_SCHEDULE_FILE`/`LINE_SCHEDULE_ID`) imports the old single-pair setup as a family. Leave it blank for normal chat pairing.

### Conventions
- User-facing text is bilingual Traditional Chinese / English. In intake, use `self.t(chinese, english)`. Elsewhere, inline both separated by `·` or a newline.
- Storage defaults to local JSON/SQLite under `LOCAL_DB` (default `<app>/.localdb/`). `STORE=firestore` swaps the schedule repo.
- Keep `.env`, `.localdb/`, photos, logs and API keys out of Git. Only `.env.example` is committed. The generated mock labels in `experiments/data/mock_labels/` are committed (even though the experiments README says they aren't), and they show real hospital names, so they stay within the team.
