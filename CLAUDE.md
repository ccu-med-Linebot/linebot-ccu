# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository layout

LINE-Yao (來吃藥) is a LINE bot demo: a caregiver photographs a medicine bag, the label is read into a schedule, the caregiver reviews and approves it, and the paired patient gets LINE reminders. If the patient doesn't confirm in time, the caregiver gets an alert.

The repo has two top-level folders, plus `render.yaml` and `.github/workflows/tests.yml`:

- `LINE-Yao/` is the bot, hosted on Render (free web service, Docker) with Supabase (Postgres + Storage) and cron-job.org as the minute scheduler. The earlier single-pair handoff copy, `Sam_Function1_LINE_Bot/`, survives only in Git history.
- `experiments/` is the Gemini vs Tesseract label-reading evaluation for a Computer Vision course report. It imports the reader code from `LINE-Yao/`: `experiments/common.py` puts that folder on `sys.path` and loads its `.env`. Changes to `LINE-Yao/f1_prepare/` therefore change the evaluation results. See `experiments/README.md` for ground-truth rules and planned scripts.

`LINE-Yao/` is self-contained, and its modules import each other at the top level (`import line_bot`, `from contract.schema import ...`). Run every app command from inside that folder.

## Commands

Python 3.11+. The bot is deployed to Render from `render.yaml` (Docker, `LINE-Yao/Dockerfile`); GitHub Actions (`.github/workflows/tests.yml`) must pass before Render deploys.

```bash
cd LINE-Yao
python -m venv .venv && .venv/bin/python -m pip install -r requirements.txt pytest
cp .env.example .env          # then fill in credentials; STORE=sqlite keeps data in .localdb/

# Tests live in LINE-Yao/tests (conftest.py puts LINE-Yao on sys.path and ignores the local .env)
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest -q tests/test_scheduler.py::test_taken_after_the_alert_tells_the_caregiver
# The same suite on Postgres (CI does both); start one with:
#   docker run -d --rm -p 55432:5432 -e POSTGRES_PASSWORD=test -e POSTGRES_DB=lineyao postgres:16-alpine
TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/lineyao TEST_STORE=postgres .venv/bin/python -m pytest -q

# LINE bot locally (webhook at /line/webhook; LINE needs an HTTPS tunnel to it)
.venv/bin/python -m uvicorn line_bot:app --port 8001
python tools/set_webhook.py https://<public url>   # verify and save the webhook with LINE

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
- **Storage** goes through `line_store.Store` (families, per-family key/value state, photos, doses, receipts, a shared cache). `SqliteStore` is for local runs and tests; `line_store_pg.PostgresStore` (`STORE=postgres`) uses Supabase Postgres (schema `line_yao`, not exposed to Supabase's REST API) and a private Supabase Storage bucket over REST. Never add SQL outside the store modules; add a Store method and implement it in both backends, and cover it in `tests/test_store_contract.py`.
- **Families**: one caregiver and at most one patient each; the patient joins with a one-time invite code (10 hex chars, stored hashed, 15 minutes).
- **Sessions**: `line_bot.session(state, family)` lazily builds a `Bot` (reminders, patient cards, photo URLs) and a `CaregiverIntake` (label reading, row review, clocks). Both only cache what is in the store, so a restart loses nothing. Per-family state keys include `draft`, `active`, `mode`, `row_confirmed`, `reminder_settings`, `reminders_from`, `sharing_paused`, `patient_update`.
- **`/healthz`** returns the deployed `commit` (`RENDER_GIT_COMMIT`) and `last_scheduled_tick_seconds_ago`, which shows from outside whether cron-job.org is getting through.
- **Webhook** verifies the `x-line-signature` HMAC, drops events whose `webhookEventId` was already handled (LINE redelivery), and routes by membership and role. A label photo gets an immediate "reading" reply; the reading result is pushed. Patient postbacks go to `Bot.confirm` (Taken), which replies to the patient and pushes the caregiver a ✓ Taken (or Taken late) card; a dose's `notified` flag stays False until that push succeeds, and `Bot.tick` retries it. A label photo starts LINE's free loading animation and its result is replied (free); it is pushed only if the reply token has expired. The LINE free plan has a monthly push quota, so prefer replies wherever the user just acted.
- **Scheduling**: on Render (`SCHEDULER=cloud`) cron-job.org calls `/tasks/tick` (header `X-Tick-Token`) every minute; any request that wakes the instance also runs `catch_up`. Locally (`SCHEDULER=local`) a 5 s loop does it. `Bot._tick` creates reminders due after `reminders_from` and within the last 6 hours (so downtime is caught up but a newly set time never fires backwards), sends late ones marked as late, and alerts the caregiver after `LINE_ALERT_MINUTES`. `LINE_TEST_ONLY=1` means the patient triggers reminders with `/test`. Tests drive time through `Bot(now=...)`.
- **Row-by-row review**: a draft holds up to 10 medicines (`MAX_MEDICINES`). Each row card has Confirm / Edit / photo actions; `row_confirmed` tracks checked rows, any edit or photo change unchecks that row, and `approve()` requires every row confirmed. Removed drug IDs are never reused because older Flex cards may still reference them.
- **Pill photos come only from the caregiver** (TFDA reference photos were dropped on purpose). A row card without a photo sets mode `pill:<schedule>:<drug>` so the next image is that pill's photo; photos are resized with `f1_prepare/images.thumbnail` and are what the elder sees in reminders and `/meds`. TFDA is used only to check names (✓ badge); renaming a drug rechecks the name and keeps the photo.
- **Telling the elder**: `Bot.share_update(revision)` queues the medicine card; the revision prefix (`medicines/`, `times/`, `photo/`, `paired/`) picks its first line. `caregiver_input` runs `bot.tick` right after each caregiver action, so approvals, new times and a reminder set for the current minute arrive at once. A reminder time saved within `LATE_AFTER` (2 min) after its clock still fires.
- Photos are served from `/line/photos/{family}/...` with HMAC-signed, expiring URLs built from `PUBLIC_BASE_URL` or Render's `RENDER_EXTERNAL_URL`.
- `line_menu.py` has the Flex-message helpers (`card`, `text_line`, `message_action`) and the caregiver rich menu (`caregiver-menu.png`).

### Conventions
- The LINE account is named 來吃藥 because LINE does not allow "LINE" in account names. Text users see (messages, cards, the rich menu bar) says 來吃藥, never "LINE-Yao"; LINE-Yao is only the project and repository name.
- User-facing text is bilingual Traditional Chinese / English. In intake, use `self.t(chinese, english)`. Elsewhere, inline both separated by `·` or a newline.
- `LOCAL_DB` (default `LINE-Yao/.localdb/`) holds the SQLite store and the Gemini cooldown file. The F1 web API (`f1_prepare/store.py`) has its own JSON/Firestore schedule repo; the LINE bot does not use it.
- Keep `.env`, `.localdb/`, photos, logs and API keys out of Git. Only `.env.example` is committed. The generated mock labels in `experiments/data/mock_labels/` are committed (even though the experiments README says they aren't), and they show real hospital names, so they stay within the team.
