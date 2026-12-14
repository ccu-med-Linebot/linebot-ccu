# LINE-Yao (來吃藥)

**Team:** Htet Myat Aung · Sam (王有財) · Quang-Huy Nguyễn · Joshua Rico · 劉亮萱 (Emily)

LINE-Yao is a LINE bot that helps a family caregiver manage an elder's medicines. On LINE the account is called **來吃藥**, because LINE doesn't allow "LINE" in account names.

1. The caregiver photographs a prescription label. The bot reads it with **Gemini** and **Tesseract OCR**, and checks each medicine name against the **TFDA** drug list.
2. The caregiver checks the result **one row (medicine) at a time** and photographs each pill.
3. At each reminder time, the paired elder gets a card with the pill photos and a **Taken** button.
4. The caregiver gets a ✓ message when the elder taps Taken, or an alert if they don't.

| Folder or file | What it is |
|---|---|
| [`LINE-Yao/`](LINE-Yao/) | The bot. Setup and deployment steps are in [its README](LINE-Yao/README.md). |
| [`experiments/`](experiments/) | Gemini vs Tesseract label-reading evaluation for the Computer Vision course report. |
| [`render.yaml`](render.yaml) | Render deployment blueprint. |
| [`.github/workflows/tests.yml`](.github/workflows/tests.yml) | Tests that must pass before each deploy. |

## Contents
- [System framework](#system-framework)
  - [Overall system design](#overall-system-design)
  - [Block diagram](#block-diagram)
  - [Flowchart](#flowchart)
- [Models and algorithms](#models-and-algorithms)
- [License](#license)

---

## System framework

### Overall system design

LINE-Yao is a chatbot with no app to install. Both users talk to the 來吃藥 LINE account, and the bot decides from each person's **role** (caregiver or elder) what they can do.

| Layer | Technology | Role |
|---|---|---|
| User interface | LINE Messaging API: chat, Flex Message cards, rich menu, quick replies | Caregiver and elder interact only through LINE. |
| Application | Python 3.12, FastAPI, Uvicorn, in a Docker container on **Render** | Receives LINE webhooks, runs the caregiver workflow, schedules reminders. |
| Label reading | **Gemini** vision-language model (Google GenAI API) plus **Tesseract OCR 5** (`chi_tra` + `eng`) and rule-based parsing | Turns a photo of a drug bag into structured medicine records. |
| Drug knowledge | TFDA drug appearance list (6,118 solid oral products) with **RapidFuzz** fuzzy matching | Checks that each medicine name is a real, registered product. |
| Data | **Supabase**: Postgres (schema `line_yao`) and a private Storage bucket | Pairings, prescriptions, reminder settings, dose history, pill photos. |
| Scheduling | **cron-job.org** calling `/tasks/tick` every minute, plus a catch-up whenever the server wakes | Sends due reminders and alerts, and keeps the free server awake. |
| Quality | pytest (SQLite and Postgres), GitHub Actions | Every push is tested; Render deploys only after the checks pass. |

Design principles:
- **Never guess a dose.** If the label doesn't print a value clearly, the field stays empty and the caregiver fills it in. A wrong dose is worse than a blank one.
- **The caregiver approves everything.** Nothing reaches the elder until every row has been checked and the caregiver taps **Confirm all**.
- **Nothing is lost on restart.** All state lives in the database. The server only caches it, so a sleeping or restarted instance picks up where it left off.
- **Every message is sent once.** Reminders and notices carry an idempotency key, so retries never create duplicates.

### Block diagram

```mermaid
flowchart LR
    subgraph Users
        CG["Caregiver<br/>(LINE app)"]
        EL["Elder<br/>(LINE app)"]
    end

    LINE["LINE Platform<br/>Messaging API"]
    CRON["cron-job.org<br/>every minute"]

    subgraph Render["Render web service (Docker)"]
        WH["Webhook<br/>/line/webhook<br/>signature check, routing"]
        INT["Caregiver intake<br/>label → rows → approval"]
        BOT["Reminder engine<br/>Bot.tick"]
        PH["Photo server<br/>/line/photos (signed URLs)"]
        subgraph Reader["Label reader (f1_prepare)"]
            VLM["Gemini VLM"]
            OCR["Tesseract OCR<br/>+ rule parser"]
            CHK["Field checks"]
            TFDA["TFDA name<br/>matching"]
        end
    end

    subgraph Supabase
        PG[("Postgres<br/>families · state · doses")]
        ST[("Storage<br/>pill & label photos")]
    end

    GEM["Google Gemini API"]

    CG <--> LINE
    EL <--> LINE
    LINE -- "webhook events" --> WH
    WH --> INT
    WH --> BOT
    INT --> Reader
    VLM --> GEM
    INT --> PG
    INT --> ST
    BOT --> PG
    BOT -- "push: reminders, alerts, ✓ Taken" --> LINE
    INT -- "reply: cards" --> LINE
    CRON -- "/tasks/tick" --> BOT
    LINE -- "loads images" --> PH
    PH --> ST
```

### Flowchart

The flow from pairing to a confirmed dose:

```mermaid
flowchart TD
    A([Both add 來吃藥 on LINE]) --> B[Caregiver taps Caregiver<br/>and gets a one-time invite code]
    B --> C[Elder taps Patient<br/>and pastes the code within 15 min]
    C --> D[Caregiver sends a photo<br/>of the prescription label]
    D --> E[Gemini reads the label<br/>into structured JSON]
    E --> F{Usable result?}
    F -- yes --> G[Tesseract fills missing<br/>dose or meal fields if it agrees]
    F -- no --> H[Tesseract OCR +<br/>rule parser as fallback]
    G --> I[Field checks: never guess,<br/>flag unclear values]
    H --> I
    I --> J[Match each name<br/>against the TFDA list]
    J --> K[Row card: one medicine<br/>with its details and flags]
    K --> L[Caregiver photographs the pill]
    L --> M{Details correct?}
    M -- no --> N[Edit name, dose,<br/>times or meal] --> K
    M -- yes --> O[✓ This row is correct]
    O --> P{All rows checked?}
    P -- no --> K
    P -- yes --> Q[Confirm all:<br/>prescription becomes active]
    Q --> R[Caregiver sets reminder times<br/>morning / noon / evening / bedtime]
    R --> S[Elder gets the updated<br/>medicine list at once]
    S --> T[[Every minute: check the clock]]
    T --> U{Reminder due?}
    U -- no --> T
    U -- yes --> V[Elder gets a reminder card<br/>with pill photos and Taken]
    V --> W{Taken within<br/>LINE_ALERT_MINUTES?}
    W -- yes --> X[Recorded ✓ to elder<br/>✓ 已服藥 to caregiver]
    W -- no --> Y[Alert to caregiver] --> Z{Taken later?}
    Z -- yes --> X2[已補服藥 Taken late<br/>to caregiver]
```

---

## Models and algorithms

### 1. Label reading with a vision-language model (Gemini)
- **Model:** Gemini (default `gemini-3.5-flash-lite`) with high media resolution, so small print on drug bags is legible.
- **Structured output:** the photo and a prompt go to Gemini, which must answer in a fixed **JSON schema**: one record per medicine with name, `pills_per_dose`, time slots, meal timing, printed instructions, colour, shape and `reader_flags`.
- **No-inference prompt.** The prompt forbids inferring anything that isn't printed:
  - A frequency alone such as "TID" or "每日三次" gives no time slots.
  - Fractions such as "半顆" or "1/2" give no dose.
  - "As needed" directions stay empty.
  - Uncertain fields are listed in `reader_flags` and returned as null.
- **Reliability:**
  - The bot tries a **chain of models** (`GEMINI_MODELS`).
  - A model that hits its quota or rate limit gets a **cooldown** and is skipped.
  - Answers are kept in a **result cache** (32 entries, 6 hours), so re-sending the same photo doesn't call the API again.

### 2. Tesseract OCR and the rule-based parser
- **Two Tesseract 5 passes** (page segmentation mode 6). First English only, which keeps bilingual labels' English headings intact, then Traditional Chinese plus English.
- **Rule parser.** Regular expressions find:
  - the medicine-name field
  - dose counts, including Chinese numerals (一, 兩, 三 …), converted to numbers
  - slot words (早上 → morning, 中午 → noon, 晚上 → evening, 睡前 → bedtime)
  - meal words (飯前 / 飯後)
- **Fallback:** if Gemini is unavailable or returns nothing usable, OCR reads the label on its own. If OCR finds text but can't identify the fields, the caregiver is asked to retake the photo.
- **Gap filling (`supplement.fill_gaps`):** when Gemini leaves a dose or meal field empty, OCR may fill it, but only when it identifies the **same medicine unambiguously** and agrees with every value both readers returned. If they disagree, the row is flagged for review.
- **Low CPU priority:** OCR runs at the lowest CPU priority so the bot keeps answering on a small server.

### 3. Field validation (`check_fields`)
Each extracted medicine passes deterministic checks before the caregiver sees it:
- Doses must be whole numbers of at least 1. Fractions, ranges, decimals and tapering or alternating directions (半, 1/2, 隔日, 遞減 …) clear the dose and slots and flag the row.
- "As needed" wording (PRN, 必要時, 疼痛時) clears the slots.
- Printed daily frequency is collected from Chinese (每日三次), Latin codes (QD/BID/TID/QID) and English ("twice daily"). If it conflicts with the printed slots, the slots are cleared.
- A missing strength, or contradictory meal words (both 飯前 and 飯後), are flagged.

### 4. TFDA drug-name matching
The bot checks each printed name against the **TFDA drug appearance list** (6,118 solid oral products), shown as "✓ TFDA match" or a warning to check the spelling.
- **Normalisation:**
  - Unicode NFKC and upper case.
  - Remove maker tags in quotes, brackets, punctuation and dosage-form words (膜衣錠, 膠囊, F.C., TABLETS …).
  - Pull the **strength** out separately in canonical form, e.g. 5毫克 → `5MG`.
  - Remove salt words (SODIUM, HCL, BESYLATE …) to get the **active ingredient**.
- **Matching order:**
  1. a generic ingredient name matches every product with that ingredient
  2. an exact normalised name
  3. **fuzzy match** with RapidFuzz: `token_sort_ratio` for English and `ratio` for Chinese, threshold **95**
- The threshold is conservative on purpose: a wrong match is worse than none. Any product within **3 points** of the best counts as a tie.
- **Disambiguation:** look-alike products are narrowed by the printed strength, then tablet vs capsule, then colour. If more than one product is left, the result is "ambiguous" and the caregiver checks it.

### 5. Row-by-row review and approval
- A prescription is a **versioned draft** of up to 10 medicines.
- Every button on a card carries the draft's version, so a tap on an outdated card is refused and the latest card is shown.
- Each row needs complete details and a pill photo before it can be confirmed.
- Editing a row or changing its photo **unchecks** that row.
- **Confirm all** needs every row checked. It turns the draft into the **active** prescription. The scheduler only ever reads the active one, so editing never disturbs running reminders.
- Medicine IDs are never reused, because old cards in the chat may still refer to them.

### 6. Reminder scheduling
- **Slots and clocks:** each medicine has slots (morning / noon / evening / bedtime). The family's settings map each slot to a clock time in Taipei time (UTC+8).
- **Deterministic reminder IDs:** each reminder's ID is a **UUIDv5** of (elder, prescription, date, slot, clock time). Repeated checks therefore find the same reminder rather than creating a new one. A new clock time creates a new ID.
- **When a reminder is created:**
  - only for times after the settings were saved (with 2 minutes' grace), so a newly set time never fires backwards
  - only up to 6 hours late, so a server outage is caught up without stale reminders
  - reminders sent more than 2 minutes late are marked as late
- **Alerts:** if Taken isn't tapped within `LINE_ALERT_MINUTES` (default 30), the caregiver is alerted.
- **Confirmation:**
  - Taken is accepted only for a reminder that was sent and not replaced.
  - The caregiver's ✓ notice is tracked by a `notified` flag and retried until it is delivered.
- **Exactly-once delivery:** every push carries an `X-Line-Retry-Key` derived from the reminder ID, so LINE drops duplicates. LINE webhook events are de-duplicated by `webhookEventId`.
- **Triggers:**
  - cron-job.org calls `/tasks/tick` every minute
  - every caregiver action runs a check straight away
  - any request that wakes the server runs a catch-up
  - overlapping runs are serialised

### 7. Security and privacy
- **Webhook authenticity:** HMAC-SHA256 of the request body with the LINE channel secret, compared in constant time.
- **Pairing:**
  - Invite codes are 40-bit random values, stored only as SHA-256 hashes. Each is valid for 15 minutes and works once.
  - Leaving a pairing needs a separate confirmation nonce that expires after 5 minutes.
- **Photos:**
  - Stored in a private bucket.
  - LINE receives **signed URLs**: an HMAC over family, prescription, medicine, expiry and the image's SHA-256, valid for 24 hours.
- **Data:** tables sit in a Postgres schema that isn't exposed through Supabase's public API. Secrets live only in Render's environment.

### 8. Image processing
Photos are rotated according to their EXIF orientation and resized to at most 768 px. Transparent areas are filled with white, and the result is stored as JPEG at quality 85. That keeps storage small and images quick to load in LINE.

### 9. Evaluation (experiments)
[`experiments/`](experiments/) compares the three readers: **Gemini**, **Tesseract + rules**, and the **combined** pipeline the bot uses.
- **Test set:** 84 synthetic labels in 7 real-world layouts, plus public sample bags.
- **Ground truth:** only values actually printed on the label count.
- **Planned metrics:** each field is scored correct, abstained or wrong, with 95% Wilson confidence intervals. See [its README](experiments/README.md).

---

## License

Released under the [MIT License](LICENSE).

The TFDA lookup in `LINE-Yao/f1_prepare/data/` is derived from Taiwan FDA open data. Mock labels in `experiments/` are synthetic and marked "MOCK LABEL – FOR TESTING ONLY".
