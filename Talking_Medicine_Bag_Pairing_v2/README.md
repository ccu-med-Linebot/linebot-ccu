# Talking Medicine Bag • Pairing v2

- ดับเบิลคลิก **START-LINE-BOT.cmd** เพื่อเปิด หรือ **STOP-LINE-BOT.cmd** เพื่อหยุด
- ใช้ Python 3.11 ขึ้นไปและอินเทอร์เน็ต กด START ครั้งแรกเพื่อสร้าง `.env` ในโฟลเดอร์นี้ กรอก `LINE_CHANNEL_SECRET` และ `LINE_CHANNEL_ACCESS_TOKEN` ของบัญชี LINE ที่จะใช้ แล้วเปิด START อีกครั้งเพื่อให้ติดตั้งไลบรารี
- เวอร์ชันนี้เริ่มด้วยฐานข้อมูลของตัวเองใน `.localdb/` ให้จับคู่ในแชตและใช้ฉลากตัวอย่างสำหรับทดสอบ
- เปิดทีละเวอร์ชัน หากบอตเดิมเปิดอยู่ให้กด STOP ของเวอร์ชันเดิมก่อน
- ถ้านำ `.env` เก่ามาใช้ ให้คง `LINE_IMPORT_LEGACY` ว่างไว้สำหรับการจับคู่ผ่านแชต หากตั้งใจนำเข้าคู่เดิม ให้ตั้งเป็น `1` พร้อม LINE ID ทั้งสองบัญชีและที่อยู่ไฟล์ใบยาที่มีอยู่จริง

- ใน LINE เปิด `/menu` → **Pairing & role** เพื่อสร้างรหัสเชิญหรือเปลี่ยนคู่และบทบาท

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
3. Add the bot on both phones. The caregiver chooses **Caregiver**, opens **Pairing & role → Invite**, copies the one-time code and shares it privately with the patient. The patient chooses **Patient** and pastes the code within 15 minutes. Each caregiver can pair with one patient.
4. Use **1 Upload photos** to send a label followed by one reference photo per medicine. **2 Check & confirm** shows the original label, extracted directions and matching photographs. Edit details or replace a photo, then confirm. **3 Weekly schedule** shows the approved daily plan for Monday through Sunday in Taipei. Test mode shows a preview. Pairing and language are available from the caregiver chat menu.
5. The patient sends `/test` to see a reminder and tap **Taken**. If there is no confirmation within the configured delay, the caregiver receives an alert. The demo only records a self-reported confirmation. The HTTPS tunnel must be online to display photo previews.

The LINE workflow persists its approved schedule separately so it can send reminders without requiring an F2 detector class. The team web approval path still requires its normal detector class mapping.

## Medicines and reminder times

- **1 Upload photos** starts a draft. Use **Add medicine** to append a label and pill photo to a list of up to three medicines. **Edit / remove item** changes one medicine. **Replace entire list** starts a new draft. **Confirm all** applies the draft to the patient's reminders.
- **3 Weekly schedule → Set reminder times** sets the clock for Morning, Noon, Evening and Bedtime. Enter times in 24-hour format using Taipei time. **Enable auto alerts** switches the current family from previews to automatic LINE reminders. **Switch to test mode** enables the patient's `/test` flow again. Setting the time alone keeps the current mode.

- Setting a slot to a new upcoming time schedules a regular reminder at that time. Taken confirms that specific reminder. The same slot and clock time are delivered once per date.

## Tunnel options

If Cloudflare Quick Tunnel reports HTTP 429, keep the START window open while it retries. The waiting time is saved locally across Stop and Start. For a fixed URL, point an existing managed HTTPS tunnel to `http://127.0.0.1:8001` and set `LINE_PUBLIC_WEBHOOK_URL=https://your-host.example/line/webhook` in this folder's `.env`. START verifies and registers that URL with LINE. Run the managed tunnel separately.

## Check before sharing

Commit `.env.example` only. Keep `.env`, `.localdb/`, photos, logs, and tokens out of Git. If a credential ever appeared in Git, revoke or rotate it with its provider before coordinating any history cleanup with the team.

Run the included checks with `python -m pip install pytest`, then `python -m pytest -q contract f1_prepare/tests/test_line_intake.py f1_prepare/tests/test_line_families.py`.
