# LINE-Yao (來吃藥)

A LINE bot that helps a family caregiver manage an elder's medicines.

1. The caregiver photographs a prescription label. Gemini reads it, with Tesseract OCR as a fallback.
2. The bot checks each medicine name against the TFDA drug list (✓ TFDA match, or a warning to check the spelling), then asks the caregiver for a photo of each pill. The elder sees those photos in every reminder and in the medicine list.
3. The caregiver checks the prescription one row at a time: confirm, edit, or remove each medicine. Then they tap **Confirm all**.
4. At each reminder time, the paired elder gets a card with the pill photos and a **Taken** button. The caregiver gets a ✓ message as soon as the elder taps it, or an alert if they haven't within 30 minutes.

Each family is one caregiver and one elder. They pair with a one-time code that the caregiver shares.

## How it runs

```
LINE app ──webhook──► Render web service (Docker: FastAPI + Tesseract)
                         │  ├─► Gemini API (label reading)
cron-job.org ─every minute─►  /tasks/tick (sends due reminders, keeps the free instance awake)
                         │
                         └─► Supabase: Postgres (schema line_yao) + Storage bucket (photos)
```

- **Render free tier.** A free Render service sleeps after 15 idle minutes. The every-minute cron-job.org call keeps it awake.
- **If the bot is woken anyway**, nothing is lost:
  - The first request runs a catch-up that sends any reminder that came due in the last 6 hours, marked late, plus the caregiver alert if it is overdue.
  - A label photo gets an instant "Reading it now…" reply. Gemini runs straight away, and the result arrives as a second message.
  - LINE redelivers events the sleeping instance missed, and each event is handled once.
- **Health data.** Prescriptions and photos are health data. Supabase stores them in a private schema and a private bucket that only the bot's service key can reach. Use a paid Gemini key before reading real patients' prescriptions, because the free tier may use inputs to improve Google's products.

## One-time setup

You need a LINE Messaging API channel, a Gemini API key, and free accounts on Supabase, Render and cron-job.org.

### 1. Supabase
1. Create a project. Pick a region near Taiwan, for example Tokyo or Singapore.
2. Copy these three values into `LINE-Yao/.env` on your computer. Don't paste them into chat or commit them.
   - **`DATABASE_URL`:** Connect → **Session pooler** connection string, which uses port 5432. Render needs this pooler address because Supabase's direct connection is IPv6 only. Don't use the Transaction pooler on port 6543: the bot refuses it, because it keeps a setting on each connection. Replace `[YOUR-DATABASE-PASSWORD]` with the password, percent-encoding special characters (`@` → `%40`, `#` → `%23`, `/` → `%2F`).
   - **`SUPABASE_URL`:** Project Settings → API → Project URL, for example `https://<project-ref>.supabase.co`.
   - **`SUPABASE_SERVICE_ROLE_KEY`:** Project Settings → API → the `service_role` key. It bypasses every security rule, so keep it secret.
3. Run `python tools/check_supabase.py`. It connects through the pooler, creates the `line_yao` schema, its tables and the private `line-yao-photos` bucket if they're missing, and tests a read, a write and a photo upload. It prints a fix for anything that fails and never prints a secret.

You can create the bucket by hand (Storage → New bucket, Public off), but you don't have to. The bot creates it on first start.

Latency: Render has no Tokyo region, and Singapore is the closest. Each query between them takes about 70 ms, so a caregiver card that makes several queries takes a fraction of a second longer. If that becomes noticeable, a Singapore Supabase project would remove most of it.

### 2. Render
1. **New → Blueprint**, then choose this GitHub repository. Render reads [`render.yaml`](../render.yaml). While the bot is being tested, `render.yaml` deploys the `feature/cloud-v1` branch, so pick that branch when Render asks. If you create the service by hand instead, use runtime Docker, root directory `LINE-Yao`, health check path `/healthz`, and region Singapore.
2. Paste the secrets it asks for: the LINE channel secret and access token, `GEMINI_API_KEY`, and the three Supabase values.
3. Render builds the Docker image and deploys it. From then on, every push to the deployed branch that passes the GitHub Actions tests deploys automatically. That branch is `feature/cloud-v1` while testing, and `main` after the merge.
4. Note the service URL (`https://line-yao-xxxx.onrender.com`) and the generated `TICK_TOKEN` (**Environment** tab).

### 3. LINE webhook
Run this once from your computer, with `LINE_CHANNEL_ACCESS_TOKEN` in `LINE-Yao/.env`:
```bash
python tools/set_webhook.py https://line-yao-xxxx.onrender.com
```
It checks `/healthz`, has LINE verify the webhook, and saves it. In the LINE Developers Console (Messaging API tab), turn on **Use webhook** and **Webhook redelivery**, and turn off auto-reply messages.

### 4. cron-job.org
Create a cron job with these settings:
- **URL:** `https://line-yao-xxxx.onrender.com/tasks/tick`
- **Schedule:** every minute
- **Request method:** POST. Under **Advanced → Headers**, add `X-Tick-Token` with the `TICK_TOKEN` value from Render.
- **Notifications:** turn on failure notifications so you hear if the bot stops answering. The first call after a sleep can take up to a minute, so an occasional timeout there is expected.

To check it's working, open `https://<your-app>.onrender.com/healthz`. `last_scheduled_tick_seconds_ago` should stay under about 60, and `commit` shows which version is live.

**LINE message quota:** on LINE's free plan, push messages are limited per month (300 on this channel). Reminders, alerts, Taken notices and updates to the elder are pushes. Replies to someone who just sent a message are free. Once the quota is used up, pushes fail until next month. Check usage in LINE Official Account Manager, and upgrade the plan before real use.

### 5. Try it on two phones
1. Both people add the bot as a friend.
2. The caregiver taps **Caregiver**, then **Pairing & role → Invite**, and sends the code to the elder privately. The elder taps **Patient** and pastes the code within 15 minutes.
3. The caregiver uses **1 Upload photos** to send a label. Each row card then waits for that pill's photo (tap **Take photo** or **Choose photo**), after which the caregiver taps **✓ This row is correct**.
4. In **Set reminder times**, the caregiver sets the clock for each slot, then taps **Enable auto alerts**.
5. At the reminder time, the elder taps **Taken** and gets "Recorded ✓".

## Using the bot

| Caregiver | Where |
|---|---|
| Start with a label | **1 Upload photos** (rich menu), or `/label` |
| Check rows | **2 Check & confirm**, `/review`, `/row 3`, `/summary` |
| Edit a row | **Edit** on the row card (guided), or `/edit d1 \| name \| 1 \| morning,evening \| after` |
| Use your own pill photo | **Use my own photo** on the row card |
| Add another label (up to 10 medicines) | **Add medicine** |
| Reminder times and test mode | **3 Weekly schedule → Set reminder times** |

The elder can use `/meds` to see current medicines and `/test` for a test reminder (test mode only). They can switch language with `/en` or `/zh`.

## Local development

Use Python 3.11 or later. Tesseract with `chi_tra` and `eng` is optional. Without it, the bot only uses Gemini.

```bash
cd LINE-Yao
python -m venv .venv && .venv/bin/python -m pip install -r requirements.txt pytest
cp .env.example .env    # STORE=sqlite keeps data in .localdb/
.venv/bin/python -m uvicorn line_bot:app --port 8001
```

To talk to it from LINE, point an HTTPS tunnel at port 8001, for example `cloudflared tunnel --url http://127.0.0.1:8001`. Then run `tools/set_webhook.py <tunnel URL>`. Use a separate test LINE channel so you don't take over the live bot's webhook.

The standalone label reader is at `.venv/bin/python -m uvicorn f1_app:app --port 8000`, then open http://127.0.0.1:8000/api/label-reader.

### Tests
```bash
.venv/bin/python -m pytest -q                                   # SQLite
TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/lineyao \
  TEST_STORE=postgres .venv/bin/python -m pytest -q             # everything on Postgres
```

To get a throwaway Postgres for the second command, run `docker run -d --rm -p 55432:5432 -e POSTGRES_PASSWORD=test -e POSTGRES_DB=lineyao postgres:16-alpine`. GitHub Actions runs both suites and a Docker build on every push.

## Keep out of Git
Only commit `.env.example`. Keep `.env`, `.localdb/`, photos, logs and keys out of the repository. If a credential ever reaches Git, revoke it with its provider first.
