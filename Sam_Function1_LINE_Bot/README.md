# Sam's Function 1 and LINE Bot

This folder is a standalone handoff for the Talking Medicine Bag project. It contains the Function 1 prescription reader (Gemini and Tesseract fallback), the LINE caregiver upload/review flow, and the LINE reminder bot. The team's schedule contract and demo fixtures are included so this folder can run independently of the rest of the team repository.

- `f1_prepare/` — label reader, field checks, TFDA lookup and Schedule API.
- `line_bot.py` and `line_intake.py` — LINE webhooks, caregiver menu, photo input, and reminders.
- `contract/` — shared data models, pill class definitions, and sample data.
- `f2_check/slot_times.json` — default reminder times from the team project.

## Set up locally

From this folder, use Python 3.11 or later. On Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Put Gemini and LINE credentials in the local `.env`. For local OCR, install Tesseract with Traditional Chinese (`chi_tra`) and English (`eng`) language data and set `TESSERACT_PATH` if the executable is outside PATH. The default data store is local JSON/SQLite.

To open the local label reader, run `.\.venv\Scripts\python.exe -m uvicorn f1_app:app --port 8000` and visit [the label reader](http://127.0.0.1:8000/api/label-reader). It saves a draft. The API is documented at [local API docs](http://127.0.0.1:8000/docs). Keep this server on the local machine.

## Run the LINE demo

On Windows, double-click `START-LINE-BOT.cmd` after configuring `.env`. It starts the local bot, connects a temporary HTTPS tunnel if needed, and verifies the Webhook URL with LINE. Keep the window open during the demo, and double-click `STOP-LINE-BOT.cmd` to shut down the bot and tunnel. If LINE reports that **Use webhook** is off, switch it on once in the LINE Developers Console. The equivalent manual steps follow.

1. Start the bot from this folder with `.\.venv\Scripts\python.exe -m uvicorn line_bot:app --port 8001 --no-access-log`.
2. Point a public HTTPS tunnel at port 8001. Register its `/line/webhook` URL in the LINE Developers Console, use **Verify**, and turn on **Use webhook**.
3. While `LINE_SETUP=1`, have each of the two test accounts add the bot and send `/id` in its private chat. Save the two returned IDs in `.env`. Change `LINE_SETUP` to `0` and restart the bot.
4. The caregiver sends `/menu` or `/en`, uploads a de-identified mock label, checks the draft, and approves it from the chat. **Add pill photo** attaches a reference to the active schedule. The draft review card can also attach a photo to its own draft before approval.
5. The patient sends `/test` to see a reminder and tap **Taken**. If there is no confirmation within the configured delay, the caregiver receives an alert. The demo only records a self-reported confirmation. The HTTPS tunnel must be online to display photo previews.

The LINE workflow persists its approved schedule separately so it can send reminders without requiring an F2 detector class. The team web approval path still requires its normal detector class mapping.

## Check before sharing

Commit `.env.example` only. Keep `.env`, `.localdb/`, photos, logs, and tokens out of Git. If a credential ever appeared in Git, revoke or rotate it with its provider before coordinating any history cleanup with the team.

Run the included checks with `python -m pip install pytest`, then `python -m pytest -q contract f1_prepare/tests/test_line_intake.py`.
