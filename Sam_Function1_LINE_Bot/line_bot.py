"""Standalone LINE demo for one approved F1 schedule and one caregiver."""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from threading import Lock
from time import time as unix_time
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import Response

from contract.schema import SLOTS, Schedule
from f1_prepare.store import make_repo
from line_intake import CaregiverIntake, card, message_action, thumbnail, text_line

ROOT = Path(__file__).resolve().parent
TAIPEI = timezone(timedelta(hours=8), "Asia/Taipei")
SLOT_NAMES = {"morning": "早上", "noon": "中午", "evening": "晚上", "bedtime": "睡前"}
log = logging.getLogger(__name__)


class Bot:
    def __init__(self, schedule, patient, caregiver, secret, token, path, times, delay):
        if not schedule.approved or not schedule.drugs or any(
            not drug.slots or drug.pills_per_dose is None for drug in schedule.drugs
        ):
            raise ValueError("Use an approved schedule with complete doses and slots.")
        if patient == caregiver or not all(re.fullmatch(r"U[0-9a-f]{32}", uid) for uid in (patient, caregiver)):
            raise ValueError("Configure two distinct LINE user IDs.")
        if not 1 <= delay <= 1440:
            raise ValueError("LINE_ALERT_MINUTES must be between 1 and 1440.")
        self.schedule, self.patient, self.caregiver = schedule, patient, caregiver
        self.secret, self.token = secret.encode(), token
        self.path, self.times, self.delay = path, times, timedelta(minutes=delay)
        self.schedule_lock = Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS doses (
                id TEXT PRIMARY KEY, slot TEXT NOT NULL, due TEXT NOT NULL,
                reminded INTEGER NOT NULL DEFAULT 0, confirmed INTEGER NOT NULL DEFAULT 0,
                alerted INTEGER NOT NULL DEFAULT 0, cancelled INTEGER NOT NULL DEFAULT 0
            )""")
            if "cancelled" not in {row[1] for row in db.execute("PRAGMA table_info(doses)")}:
                db.execute("ALTER TABLE doses ADD COLUMN cancelled INTEGER NOT NULL DEFAULT 0")
            db.execute("CREATE TABLE IF NOT EXISTS line_languages (user_id TEXT PRIMARY KEY, language TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS line_pill_photos (
                schedule_id TEXT NOT NULL, drug_id TEXT NOT NULL, image BLOB NOT NULL,
                PRIMARY KEY (schedule_id, drug_id)
            )""")
            self.languages = dict(db.execute("SELECT user_id, language FROM line_languages"))

    def set_language(self, user, language):
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO line_languages VALUES (?, ?)", (user, language))
        self.languages[user] = language

    def english(self, user):
        return self.languages.get(user) == "en"

    def patient_menu(self):
        if self.english(self.patient):
            actions = [message_action("Send test reminder", "/test")] if not self.times else []
            return card("Medication reminders", [text_line("Use the Taken button after taking your medication.")],
                        [*actions, message_action("繁體中文", "/zh")])
        actions = [message_action("測試提醒", "/test")] if not self.times else []
        return card("用藥提醒", [text_line("服藥後請點選「已服藥」。")],
                    [*actions, message_action("English", "/en")])

    def connect(self):
        return sqlite3.connect(self.path, timeout=15)

    def queue_test(self, user, event_id, now):
        if self.times or user != self.patient or not event_id:
            return
        dose_id = str(uuid5(NAMESPACE_URL, f"line-test/{event_id}"))
        with self.schedule_lock, closing(self.connect()) as db, db:
            slot = next(slot for slot in SLOTS if any(slot in drug.slots for drug in self.schedule.drugs))
            db.execute("INSERT OR IGNORE INTO doses (id, slot, due) VALUES (?, ?, ?)",
                       (dose_id, slot, now.isoformat()))

    def push(self, user, message, key):
        response = httpx.post(
            "https://api.line.me/v2/bot/message/push",
            headers={"Authorization": f"Bearer {self.token}", "X-Line-Retry-Key": str(uuid5(NAMESPACE_URL, key))},
            json={"to": user, "messages": [message]}, timeout=8,
        )
        if response.status_code != 409 or not response.headers.get("x-line-accepted-request-id"):
            response.raise_for_status()

    def tick(self, now):
        with self.schedule_lock:
            self._tick(now)

    def _tick(self, now):
        with closing(self.connect()) as db, db:
            for slot, clock in self.times.items():
                due = datetime.combine(now.date(), clock, TAIPEI)
                if due <= now < due + timedelta(minutes=2) and any(slot in drug.slots for drug in self.schedule.drugs):
                    key = f"{self.patient}/{self.schedule.schedule_id}/{due.date()}/{slot}"
                    db.execute("INSERT OR IGNORE INTO doses (id, slot, due) VALUES (?, ?, ?)",
                               (str(uuid5(NAMESPACE_URL, key)), slot, due.isoformat()))
        with closing(self.connect()) as db:
            pending = db.execute(
                "SELECT id, slot, due FROM doses WHERE confirmed = 0 AND alerted = 0 AND cancelled = 0 ORDER BY due"
            ).fetchall()
            for dose_id, slot, due_text in pending:
                with db:
                    # Serialize the send and state change with confirmation writes.
                    db.execute("BEGIN IMMEDIATE")
                    reminded, confirmed, alerted = db.execute(
                        "SELECT reminded, confirmed, alerted FROM doses WHERE id = ?", (dose_id,)
                    ).fetchone()
                    if confirmed or alerted:
                        continue
                    due = datetime.fromisoformat(due_text)
                    try:
                        if now >= due + self.delay:
                            self.push(self.caregiver, self.alert(due), f"{dose_id}/alert")
                            db.execute("UPDATE doses SET alerted = 1 WHERE id = ?", (dose_id,))
                        elif not reminded:
                            self.push(self.patient, self.reminder(slot, dose_id), f"{dose_id}/reminder")
                            db.execute("UPDATE doses SET reminded = 1 WHERE id = ?", (dose_id,))
                    except httpx.HTTPError as error:
                        log.warning("LINE delivery failed (%s)", type(error).__name__)

    def reminder(self, slot, dose_id):
        drugs = [drug for drug in self.schedule.drugs if slot in drug.slots]
        if self.english(self.patient):
            meals = {"before": " (before food)", "after": " (after food)"}
            lines = [f"{drug.name}: {drug.pills_per_dose} {'pill' if drug.pills_per_dose == 1 else 'pills'}"
                     f"{meals.get(drug.meal, '')}" for drug in drugs]
            title = f"{'' if self.times else '[Test] '}{slot.capitalize()} medication reminder"
            label = "Taken"
        else:
            meals = {"before": "（飯前）", "after": "（飯後）"}
            lines = [f"{drug.name}：{drug.pills_per_dose} 顆{meals.get(drug.meal, '')}" for drug in drugs]
            title = f"{'' if self.times else '【測試】'}{SLOT_NAMES[slot]}用藥提醒"
            label = "已服藥"
        body = []
        photos = self.photo_urls(self.schedule.schedule_id, [drug.drug_id for drug in drugs])
        for drug, line in zip(drugs, lines):
            if body:
                body.append({"type": "separator", "color": "#DCEBE6"})
            body.append(text_line(line, bold=True, size="lg"))
            if url := photos.get(drug.drug_id):
                body.append({"type": "image", "url": url, "size": "full",
                             "aspectRatio": "4:3", "aspectMode": "fit", "backgroundColor": "#ECF5F2"})
        return card(title, body, [
            {"type": "postback", "label": label, "data": f"confirm={dose_id}", "displayText": label}
        ])

    def photo_signature(self, schedule_id, drug_id, expires, image):
        digest = hashlib.sha256(image).hexdigest()
        payload = f"pill-photo/{schedule_id}/{drug_id}/{expires}/{digest}".encode()
        return hmac.digest(self.secret, payload, "sha256").hex()

    def photo_urls(self, schedule_id, drug_ids):
        with closing(self.connect()) as db:
            images = {drug_id: image for drug_id, image in db.execute(
                "SELECT drug_id, image FROM line_pill_photos WHERE schedule_id = ?", (schedule_id,)
            ) if drug_id in drug_ids}
        if not images:
            return {}
        try:
            response = httpx.get("https://api.line.me/v2/bot/channel/webhook/endpoint",
                                 headers={"Authorization": f"Bearer {self.token}"}, timeout=4)
            response.raise_for_status()
            endpoint = urlsplit(response.json()["endpoint"])
        except (httpx.HTTPError, ValueError, KeyError):
            log.warning("Cannot resolve the LINE photo URL")
            return {}
        if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username or endpoint.password:
            return {}
        expires = int(unix_time()) + 86400
        return {
            drug_id: f"https://{endpoint.netloc}/line/photos/{schedule_id}/{drug_id}"
                     f"?expires={expires}&signature={self.photo_signature(schedule_id, drug_id, expires, image)}"
            for drug_id, image in images.items()
        }

    def read_photo(self, schedule_id, drug_id, expires, signature):
        now = int(unix_time())
        if not now < expires <= now + 86400 or not re.fullmatch(r"[0-9a-f]{64}", signature):
            return None
        with closing(self.connect()) as db:
            row = db.execute("SELECT image FROM line_pill_photos WHERE schedule_id = ? AND drug_id = ?",
                             (schedule_id, drug_id)).fetchone()
        if not row or not hmac.compare_digest(signature, self.photo_signature(schedule_id, drug_id, expires, row[0])):
            return None
        try:
            return thumbnail(row[0])
        except ValueError:
            return None

    def alert(self, due):
        if self.english(self.caregiver):
            return card(f"{'' if self.times else '[Test] '}Dose pending", [
                text_line(f"{due:%m/%d %H:%M}  No confirmation received", bold=True),
                text_line("Please check in with your family member about this dose."),
            ])
        return card(f"{'' if self.times else '【測試】'}用藥待確認", [
            text_line(f"{due:%m/%d %H:%M}　尚未收到確認", bold=True),
            text_line("請聯絡家人，確認這一餐的用藥情況。"),
        ])

    def confirm(self, user, data):
        if user != self.patient or not data.startswith("confirm="):
            return False
        with closing(self.connect()) as db, db:
            return db.execute(
                "UPDATE doses SET confirmed = 1 WHERE id = ? AND reminded = 1 AND cancelled = 0",
                (data.removeprefix("confirm="),),
            ).rowcount > 0


def load_bot():
    if schedule_path := os.environ.get("LINE_SCHEDULE_FILE"):
        schedule = Schedule.model_validate_json(Path(schedule_path).read_text(encoding="utf-8"))
    else:
        schedule = make_repo().latest(os.environ["LINE_SCHEDULE_ID"])
        if schedule is None:
            raise ValueError("LINE_SCHEDULE_ID was not found.")
    times = json.loads(os.environ.get("LINE_SLOT_TIMES") or
                       (ROOT / "f2_check/slot_times.json").read_text(encoding="utf-8"))
    if not times or not times.keys() <= set(SLOTS) or any(
        not re.fullmatch(r"[0-9]{2}:[0-9]{2}", value) for value in times.values()
    ):
        raise ValueError("LINE_SLOT_TIMES must map slot names to HH:MM.")
    patient = os.environ["LINE_PATIENT_USER_ID"]
    caregiver = os.environ["LINE_CAREGIVER_USER_ID"]
    pair = uuid5(NAMESPACE_URL, f"{patient}/{caregiver}/{schedule.schedule_id}")
    db_path = Path(os.environ.get("LOCAL_DB", ROOT / ".localdb")) / f"line_demo_{pair}.sqlite3"
    slots = {} if os.environ.get("LINE_TEST_ONLY") == "1" else {
        slot: time.fromisoformat(value) for slot, value in times.items()
    }
    return Bot(schedule, patient, caregiver,
               os.environ["LINE_CHANNEL_SECRET"], os.environ["LINE_CHANNEL_ACCESS_TOKEN"],
               db_path, slots,
               int(os.environ.get("LINE_ALERT_MINUTES", "30")))


async def poll(bot, stop):
    while not stop.is_set():
        await asyncio.to_thread(bot.tick, datetime.now(TAIPEI))
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass


@asynccontextmanager
async def lifespan(app):
    load_dotenv(ROOT / ".env")
    app.state.secret = os.environ["LINE_CHANNEL_SECRET"].encode()
    app.state.token = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
    if not app.state.secret or not app.state.token:
        raise ValueError("Set LINE channel credentials.")
    app.state.setup = os.environ.get("LINE_SETUP") == "1"
    if app.state.setup:
        yield
        return
    app.state.bot = load_bot()
    app.state.intake = CaregiverIntake(app.state.bot)
    app.state.intake_lock = asyncio.Lock()
    stop = asyncio.Event()
    task = asyncio.create_task(poll(app.state.bot, stop))
    try:
        yield
    finally:
        stop.set()
        await task


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/line/photos/{schedule_id}/{drug_id}")
def pill_photo(request: Request, schedule_id: str, drug_id: str, expires: int, signature: str):
    bot = getattr(request.app.state, "bot", None)
    image = bot.read_photo(schedule_id, drug_id, expires, signature) if bot else None
    if image is None:
        raise HTTPException(404)
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


async def caregiver_input(state, event):
    try:
        async with state.intake_lock:
            result = await asyncio.to_thread(state.intake.handle, event)
        if not result:
            return
        if event.get("message", {}).get("type") == "image":
            await asyncio.to_thread(
                state.bot.push, state.bot.caregiver, result, f"intake/{event['message']['id']}"
            )
        else:
            await reply(state, event, result)
    except (httpx.HTTPError, sqlite3.Error) as error:
        log.warning("Caregiver request failed (%s)", type(error).__name__)


async def reply(state, event, result):
    if reply_token := event.get("replyToken"):
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.post(
                "https://api.line.me/v2/bot/message/reply",
                headers={"Authorization": f"Bearer {state.token}"},
                json={"replyToken": reply_token, "messages": [result]},
            )
            if response.is_error:
                log.warning("LINE reply failed (HTTP %s)", response.status_code)


async def patient_menu(state, event, command):
    if command in {"/en", "/zh"}:
        await asyncio.to_thread(state.bot.set_language, state.bot.patient, command[1:])
    await reply(state, event, state.bot.patient_menu())


@app.post("/line/webhook")
async def webhook(request: Request, background: BackgroundTasks):
    state = request.app.state
    body = await request.body()
    expected = base64.b64encode(hmac.digest(state.secret, body, hashlib.sha256))
    if not hmac.compare_digest(request.headers.get("x-line-signature", "").encode(), expected):
        raise HTTPException(401, "Invalid LINE signature")
    for event in json.loads(body).get("events", []):
        source = event.get("source", {})
        if source.get("type") != "user" or event.get("mode") == "standby":
            continue
        user_id = source.get("userId")
        command = (event["message"].get("text") or "").strip().lower() if event["type"] == "message" else ""
        if command == "/id":
            if user_id:
                background.add_task(reply, state, event, {"type": "text", "text": user_id})
            continue
        if state.setup:
            continue
        if command == "/test":
            if user_id == state.bot.patient and not state.bot.times:
                await asyncio.to_thread(
                    state.bot.queue_test, user_id, event.get("webhookEventId"), datetime.now(TAIPEI)
                )
            elif user_id:
                text = ("Scheduled reminders are on. Enable LINE_TEST_ONLY to use /test."
                        if user_id == state.bot.patient else
                        "請從已設定的長者帳號傳送 /test。\nSend /test from the configured patient account.")
                background.add_task(reply, state, event, {"type": "text", "text": text})
            continue
        if user_id == state.bot.caregiver:
            background.add_task(caregiver_input, state, event)
        elif source.get("userId") == state.bot.patient and (
            event["type"] == "follow" or event.get("message", {}).get("text") in {"/menu", "/start", "/en", "/zh"}
        ):
            background.add_task(patient_menu, state, event, event.get("message", {}).get("text"))
        elif event["type"] == "postback":
            await asyncio.to_thread(state.bot.confirm, source.get("userId"), event["postback"]["data"])
    return {"ok": True}

