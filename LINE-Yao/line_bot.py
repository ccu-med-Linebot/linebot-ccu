"""LINE medication reminders for independently paired families."""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
from types import SimpleNamespace
from line_families import Families
from line_menu import RichMenu
from contextlib import asynccontextmanager, closing
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from threading import Lock
from time import time as unix_time
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import Response

from contract.schema import SLOTS, Schedule
from f1_prepare.store import make_repo
from line_intake import CaregiverIntake, thumbnail
from line_menu import card, message_action, text_line

ROOT = Path(__file__).resolve().parent
TAIPEI = timezone(timedelta(hours=8), "Asia/Taipei")
SLOT_NAMES = {"morning": "早上", "noon": "中午", "evening": "晚上", "bedtime": "睡前"}
log = logging.getLogger(__name__)


class Bot:
    def __init__(self, schedule, patient, caregiver, secret, token, path, times, delay):
        if schedule is not None and (not schedule.approved or not schedule.drugs or any(
            not drug.slots or drug.pills_per_dose is None for drug in schedule.drugs
        )):
            raise ValueError("Use an approved schedule with complete doses and slots.")
        if patient == caregiver or not all(re.fullmatch(r"U[0-9a-f]{32}", uid) for uid in (patient, caregiver) if uid is not None):
            raise ValueError("Configure two distinct LINE user IDs.")
        if not 1 <= delay <= 1440:
            raise ValueError("LINE_ALERT_MINUTES must be between 1 and 1440.")
        self.schedule, self.patient, self.caregiver = schedule, patient, caregiver
        self.secret, self.token = secret.encode(), token
        self.path, self.times, self.delay = path, times, timedelta(minutes=delay)
        self.planned_times = times
        self.schedule_lock = Lock()
        self.update_retry_after = 0
        self.confirmation_retry_after = 0
        self.sharing_paused = False
        self.family = None
        self.patient_key = schedule.patient_id if schedule else None
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS doses (
                id TEXT PRIMARY KEY, slot TEXT NOT NULL, due TEXT NOT NULL,
                reminded INTEGER NOT NULL DEFAULT 0, confirmed INTEGER NOT NULL DEFAULT 0,
                alerted INTEGER NOT NULL DEFAULT 0, cancelled INTEGER NOT NULL DEFAULT 0
            )""")
            if "cancelled" not in {row[1] for row in db.execute("PRAGMA table_info(doses)")}:
                db.execute("ALTER TABLE doses ADD COLUMN cancelled INTEGER NOT NULL DEFAULT 0")
            db.execute("""CREATE TABLE IF NOT EXISTS caregiver_confirmations (
                dose_id TEXT PRIMARY KEY, patient TEXT NOT NULL, confirmed_at TEXT NOT NULL)""")
            db.execute("CREATE TABLE IF NOT EXISTS line_languages (user_id TEXT PRIMARY KEY, language TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS line_pill_photos (
                schedule_id TEXT NOT NULL, drug_id TEXT NOT NULL, image BLOB NOT NULL,
                PRIMARY KEY (schedule_id, drug_id)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS patient_update (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), revision TEXT NOT NULL)""")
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
                        [message_action("Current medicines", "/meds"), *actions, message_action("Pairing & role", "/family"), message_action("繁體中文", "/zh")])
        actions = [message_action("測試提醒", "/test")] if not self.times else []
        return card("用藥提醒", [text_line("服藥後請點選「已服藥」。")],
                    [message_action("目前藥單", "/meds"), *actions, message_action("配對與角色", "/family"), message_action("English", "/en")])

    def current_medicines(self, page=0, *, require_saved_photos=False):
        schedule = self.schedule
        english = self.english(self.patient)
        title = "Current medicines" if english else "目前藥單"
        if not schedule or self.sharing_paused:
            return card(title, [text_line("Waiting for caregiver approval." if english else "等待照顧者核准藥單。")])
        page = min(page, (len(schedule.drugs) - 1) // 3)
        drugs = schedule.drugs[page*3:page*3+3]
        photos = self.photo_urls(schedule.schedule_id, [d.drug_id for d in drugs])
        if require_saved_photos:
            with closing(self.connect()) as db:
                saved = {row[0] for row in db.execute(
                    "SELECT drug_id FROM line_pill_photos WHERE schedule_id=?", (schedule.schedule_id,))}
            if any(d.drug_id in saved and d.drug_id not in photos for d in drugs):
                raise httpx.RequestError("Photo links are temporarily unavailable")
        meals = {"before": ("飯前", "Before food"), "after": ("飯後", "After food"),
                 "none": ("不限用餐", "No meal restriction")}
        body = []
        for drug in drugs:
            if body:
                body.append({"type": "separator"})
            slots = []
            for slot in drug.slots:
                label = slot.title() if english else SLOT_NAMES[slot]
                if slot in self.times:
                    label += f" {self.times[slot]:%H:%M}"
                slots.append(label)
            dose = f"{drug.pills_per_dose} pill(s) per dose" if english else f"每次 {drug.pills_per_dose} 顆"
            details = [dose, ", ".join(slots)]
            if drug.meal in meals:
                details.append(meals[drug.meal][int(english)])
            body.extend([text_line(drug.name, bold=True, size="lg"), text_line(" · ".join(details))])
            if drug.drug_id in photos:
                body.append({"type": "image", "url": photos[drug.drug_id], "size": "full",
                             "aspectRatio": "4:3", "aspectMode": "fit"})
        actions = []
        if page*3+3 < len(schedule.drugs):
            actions.append(message_action("Next medicines" if english else "下一頁", f"/meds {page+1}"))
        actions.append(message_action("Refresh list" if english else "更新藥單", "/meds"))
        return card(title, body, actions)

    def deliver_update(self, now):
        if now.timestamp() < self.update_retry_after:
            return
        with closing(self.connect()) as db, db:
            row = db.execute("SELECT revision FROM patient_update WHERE singleton=1").fetchone()
            if not row:
                return
            revision = row[0]
            try:
                self.push(self.patient, self.current_medicines(require_saved_photos=True), f"{self.patient}/medicines/{revision}")
            except httpx.HTTPError as error:
                self.update_retry_after = now.timestamp() + 60
                log.warning("Patient update pending (%s)", type(error).__name__)
                return
            db.execute("DELETE FROM patient_update WHERE singleton=1 AND revision=?", (revision,))

    def connect(self):
        return sqlite3.connect(self.path, timeout=15)

    def queue_test(self, user, event_id, now):
        if not event_id:
            return
        dose_id = str(uuid5(NAMESPACE_URL, f"line-test/{event_id}"))
        with self.schedule_lock, closing(self.connect()) as db, db:
            if not self.schedule or self.sharing_paused or self.times or user != self.patient:
                return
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
            if self.patient and self.schedule and not self.sharing_paused:
                self.deliver_confirmations(now)
                self.deliver_update(now)
                self._tick(now)

    def scheduled_id(self, due, slot):
        day_key = f"{self.patient}/{self.schedule.schedule_id}/{due.date()}/{slot}"
        return str(uuid5(NAMESPACE_URL, f"{day_key}/{due:%H:%M}"))

    def legacy_scheduled_id(self, due, slot):
        key = f"{self.patient}/{self.schedule.schedule_id}/{due.date()}/{slot}"
        return str(uuid5(NAMESPACE_URL, key))

    def revise_pending_times(self, db, times):
        if not self.patient or not self.schedule or self.times == times:
            return
        pending = db.execute("SELECT id,slot,due,reminded FROM doses WHERE confirmed=0 AND alerted=0 AND cancelled=0")
        for dose_id, slot, due_text, reminded in pending.fetchall():
            due = datetime.fromisoformat(due_text)
            scheduled = dose_id in {self.scheduled_id(due, slot), self.legacy_scheduled_id(due, slot)}
            if scheduled and times.get(slot) == due.time():
                continue
            if scheduled or not reminded:
                db.execute("UPDATE doses SET cancelled=1 WHERE id=?", (dose_id,))

    def previous_confirmed_time(self, db, slot, due):
        start = datetime.combine(due.date(), time.min, TAIPEI)
        rows = db.execute("""SELECT id,due FROM doses WHERE slot=? AND confirmed=1 AND due>=? AND due<?
                             ORDER BY due DESC""", (slot, start.isoformat(), due.isoformat()))
        for dose_id, when in rows:
            earlier = datetime.fromisoformat(when)
            if dose_id in {self.scheduled_id(earlier, slot), self.legacy_scheduled_id(earlier, slot)}:
                return earlier
        return None

    def _tick(self, now):
        with closing(self.connect()) as db, db:
            for slot, clock in self.times.items():
                due = datetime.combine(now.date(), clock, TAIPEI)
                if due <= now < due + timedelta(minutes=2) and any(slot in drug.slots for drug in self.schedule.drugs):
                    # A pre-upgrade row at this exact time still represents the same reminder.
                    legacy_id = self.legacy_scheduled_id(due, slot)
                    if db.execute("SELECT 1 FROM doses WHERE id=? AND due=? AND cancelled=0",
                                  (legacy_id, due.isoformat())).fetchone():
                        continue
                    db.execute("""INSERT INTO doses (id, slot, due) VALUES (?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET due=excluded.due, cancelled=0
                        WHERE doses.cancelled=1 AND doses.reminded=0 AND doses.confirmed=0 AND doses.alerted=0""",
                               (self.scheduled_id(due, slot), slot, due.isoformat()))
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
                            previous = (self.previous_confirmed_time(db, slot, due)
                                        if dose_id in {self.scheduled_id(due, slot), self.legacy_scheduled_id(due, slot)}
                                        else None)
                            self.push(self.patient, self.reminder(slot, dose_id, previous=previous), f"{dose_id}/reminder")
                            db.execute("UPDATE doses SET reminded = 1 WHERE id = ?", (dose_id,))
                    except httpx.HTTPError as error:
                        log.warning("LINE delivery failed (%s)", type(error).__name__)

    def reminder(self, slot, dose_id, *, previous=None):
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
        if previous:
            note = (f"The {previous:%H:%M} reminder for this slot was already confirmed today."
                    if self.english(self.patient) else f"今天此時段 {previous:%H:%M} 的提醒已確認。")
            body.append(text_line(note, bold=True))
        photos = self.photo_urls(self.schedule.schedule_id, [drug.drug_id for drug in drugs])
        for drug, line in zip(drugs, lines):
            if body:
                body.append({"type": "separator", "color": "#DCEBE6"})
            body.append(text_line(line, bold=True, size="lg"))
            if url := photos.get(drug.drug_id):
                body.append({"type": "image", "url": url, "size": "full",
                             "aspectRatio": "4:3", "aspectMode": "fit", "backgroundColor": "#ECF5F2"})
        actions = [
            {"type": "postback", "label": label, "data": f"confirm={dose_id}", "displayText": label}
        ]
        return card(title, body, actions)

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
        prefix = f"{self.family}/" if self.family else ""
        return {
            drug_id: f"https://{endpoint.netloc}/line/photos/{prefix}{schedule_id}/{drug_id}"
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

    def deliver_confirmations(self, now):
        if now.timestamp() < self.confirmation_retry_after:
            return
        with closing(self.connect()) as db:
            pending = db.execute("""SELECT d.id, d.slot, d.due, c.confirmed_at
                FROM caregiver_confirmations c JOIN doses d ON d.id=c.dose_id
                WHERE c.patient=? ORDER BY c.confirmed_at""", (self.patient,)).fetchall()
            for dose_id, slot, due_text, confirmed_text in pending:
                due = datetime.fromisoformat(due_text).astimezone(TAIPEI)
                confirmed = datetime.fromisoformat(confirmed_text).astimezone(TAIPEI)
                if self.english(self.caregiver):
                    title = "Dose confirmed"
                    details = [f"{slot.title()} dose · {due:%m/%d %H:%M}",
                               f"Patient marked it as taken at {confirmed:%m/%d %H:%M}."]
                else:
                    title = "已確認服藥"
                    details = [f"{SLOT_NAMES[slot]}用藥 · {due:%m/%d %H:%M}",
                               f"長者於 {confirmed:%m/%d %H:%M} 回報已服藥。"]
                try:
                    self.push(self.caregiver, card(title, [text_line(detail) for detail in details]),
                              f"{dose_id}/caregiver-confirmation")
                except httpx.HTTPError as error:
                    self.confirmation_retry_after = now.timestamp() + 60
                    log.warning("Caregiver confirmation pending (%s)", type(error).__name__)
                    return
                with db:
                    db.execute("DELETE FROM caregiver_confirmations WHERE dose_id=?", (dose_id,))

    def confirm(self, user, data):
        if not user or not data.startswith("confirm="):
            return False
        dose_id = data.removeprefix("confirm=")
        with self.schedule_lock, closing(self.connect()) as db, db:
            if user != self.patient or self.sharing_paused:
                return False
            updated = db.execute("""UPDATE doses SET confirmed=1
                WHERE id=? AND reminded=1 AND cancelled=0 AND confirmed=0""", (dose_id,))
            if not updated.rowcount:
                return False
            db.execute("INSERT INTO caregiver_confirmations VALUES (?, ?, ?)",
                       (dose_id, user, datetime.now(TAIPEI).isoformat()))
            return True


def slot_times():
    times = json.loads(os.environ.get("LINE_SLOT_TIMES") or
                       (ROOT / "f2_check/slot_times.json").read_text(encoding="utf-8"))
    if not times or not times.keys() <= set(SLOTS) or any(
        not re.fullmatch(r"[0-9]{2}:[0-9]{2}", value) for value in times.values()
    ):
        raise ValueError("LINE_SLOT_TIMES must map slot names to HH:MM.")
    return {slot: time.fromisoformat(value) for slot, value in times.items()}


def load_bot():
    if schedule_path := os.environ.get("LINE_SCHEDULE_FILE"):
        schedule = Schedule.model_validate_json(Path(schedule_path).read_text(encoding="utf-8"))
    else:
        schedule = make_repo().latest(os.environ["LINE_SCHEDULE_ID"])
        if schedule is None:
            raise ValueError("LINE_SCHEDULE_ID was not found.")
    patient = os.environ["LINE_PATIENT_USER_ID"]
    caregiver = os.environ["LINE_CAREGIVER_USER_ID"]
    pair = uuid5(NAMESPACE_URL, f"{patient}/{caregiver}/{schedule.schedule_id}")
    db_path = Path(os.environ.get("LOCAL_DB", ROOT / ".localdb")) / f"line_demo_{pair}.sqlite3"
    return Bot(schedule, patient, caregiver,
               os.environ["LINE_CHANNEL_SECRET"], os.environ["LINE_CHANNEL_ACCESS_TOKEN"],
               db_path, {} if os.environ.get("LINE_TEST_ONLY") == "1" else slot_times(),
               int(os.environ.get("LINE_ALERT_MINUTES", "30")))


def session(state, family, bot=None):
    if family not in state.sessions:
        members = state.families.members(family)
        if not bot:
            bot = Bot(None, members.get("patient"), members["caregiver"],
                      state.secret.decode(), state.token, state.root / (family + ".sqlite3" if family.startswith("line_demo_") else f"line_family_{family}.sqlite3"),
                      {} if os.environ.get("LINE_TEST_ONLY") == "1" else slot_times(),
                      int(os.environ.get("LINE_ALERT_MINUTES", "30")))
            bot.patient_key = family
        bot.planned_times = slot_times()
        bot.family = family
        state.sessions[family] = SimpleNamespace(bot=bot, intake=CaregiverIntake(bot),
                                                intake_lock=asyncio.Lock(), token=state.token, families=state.families)
    return state.sessions[family]


@asynccontextmanager
async def lifespan(app):
    load_dotenv(ROOT / ".env")
    app.state.secret = os.environ["LINE_CHANNEL_SECRET"].encode()
    app.state.token = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
    if not app.state.secret or not app.state.token:
        raise ValueError("Set LINE channel credentials.")
    state = app.state
    state.root = Path(os.environ.get("LOCAL_DB", ROOT / ".localdb"))
    state.families = Families(state.root)
    state.sessions = {}
    state.pairing_lock = asyncio.Lock()
    state.rich = RichMenu(state.token)
    state.legacy = None
    if os.environ.get("LINE_IMPORT_LEGACY") == "1":
        if not all(os.environ.get(key) for key in ("LINE_PATIENT_USER_ID", "LINE_CAREGIVER_USER_ID")):
            raise ValueError("Legacy import needs both LINE_PATIENT_USER_ID and LINE_CAREGIVER_USER_ID.")
        try:
            legacy = load_bot()
        except (FileNotFoundError, KeyError) as error:
            raise ValueError("Legacy schedule unavailable. Supply an existing schedule or turn off LINE_IMPORT_LEGACY.") from error
        family = state.families.register(legacy.caregiver, legacy.patient, legacy.path.stem)
        if family == legacy.path.stem:
            state.legacy = legacy
            current = session(state, family, legacy)
            if not current.intake.read("active"):
                with closing(legacy.connect()) as db, db:
                    current.intake.save(db, "active", legacy.schedule.model_dump_json())
    with closing(state.families.connect()) as db:
        for (family,) in db.execute("SELECT family FROM members WHERE role='caregiver'"):
            session(state, family)
    stop = asyncio.Event()
    async def tick_families():
        while not stop.is_set():
            now = datetime.now(TAIPEI)
            await asyncio.gather(*(asyncio.to_thread(s.bot.tick, now) for s in list(state.sessions.values())))
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                pass
    async def refresh_caregiver_menus():
        for current in list(state.sessions.values()):
            await asyncio.to_thread(link_menu, state, current.bot.caregiver)
    menus = asyncio.create_task(refresh_caregiver_menus())
    task = asyncio.create_task(tick_families())
    try:
        yield
    finally:
        stop.set()
        menus.cancel()
        await asyncio.gather(menus, return_exceptions=True)
        await task


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/line/photos/{schedule_id}/{drug_id}")
def pill_photo(request: Request, schedule_id: str, drug_id: str, expires: int, signature: str):
    bot = request.app.state.legacy
    image = bot.read_photo(schedule_id, drug_id, expires, signature) if bot else None
    if image is None:
        raise HTTPException(404)
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@app.get("/line/photos/{family}/{schedule_id}/{drug_id}")
def family_photo(request: Request, family: str, schedule_id: str, drug_id: str, expires: int, signature: str):
    current = request.app.state.sessions.get(family)
    image = current.bot.read_photo(schedule_id, drug_id, expires, signature) if current else None
    if image is None:
        raise HTTPException(404)
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


def link_menu(state, user):
    member = state.families.membership(user)
    if not member or member[1] != "caregiver":
        return
    try:
        state.rich.link(user)
    except (httpx.HTTPError, OSError) as error:
        log.warning("Rich menu unavailable (%s)", type(error).__name__)


def welcome():
    return card("歡迎 · Welcome", [text_line("請選擇你的角色。 Choose your role.")], [
        message_action("照顧者 · Caregiver", "/caregiver"), message_action("長者 · Patient", "/patient")])


async def caregiver_input(state, event):
    try:
        async with state.intake_lock:
            member = state.families.membership(event["source"]["userId"])
            if member != (state.bot.family, "caregiver"):
                return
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
    user = event["source"]["userId"]
    if user != state.bot.patient:
        return
    if command in {"/en", "/zh"}:
        await asyncio.to_thread(state.bot.set_language, user, command[1:])
    if command and re.fullmatch(r"/meds(?: [0-9]{1,4})?", command):
        page = int(command.split()[1]) if " " in command else 0
        result = await asyncio.to_thread(state.bot.current_medicines, page)
    else:
        result = state.bot.patient_menu()
    if user == state.bot.patient:
        await reply(state, event, result)


def pairing_card(paired, role):
    label = ("照顧者 · Caregiver" if role == "caregiver" else "長者 · Patient")
    status = "已配對 · Paired" if paired else "尚未配對 · Waiting for a patient"
    actions = []
    if role == "caregiver" and not paired:
        actions.append(message_action("取得邀請碼 · Invite", "/invite"))
    actions.append(message_action("換配對 · Change role", "/change-role"))
    return card("配對與角色 · Pairing", [text_line(label, bold=True), text_line(status)], actions)


def assign_patient(bot, user):
    with bot.schedule_lock, closing(bot.connect()) as db, db:
        db.execute("UPDATE doses SET cancelled=1 WHERE confirmed=0 AND alerted=0")
        db.execute("DELETE FROM caregiver_confirmations")
        if bot.schedule and not bot.sharing_paused:
            db.execute("INSERT OR REPLACE INTO patient_update VALUES (1, ?)", (str(uuid4()),))
        bot.patient = user


def leave_pairing(current, user, nonce, role):
    bot = current.bot
    with bot.schedule_lock:
        if not current.families.leave(user, nonce, bot.family, role):
            return False
        bot.patient = None
        with closing(bot.connect()) as db, db:
            db.execute("DELETE FROM caregiver_confirmations")
            if bot.schedule:
                current.intake.save(db, "sharing_paused", "1")
        if bot.schedule:
            bot.sharing_paused = True
        return True


async def unlink_menu(state, user):
    member = state.families.membership(user)
    if member and member[1] == "caregiver":
        return
    try:
        await asyncio.to_thread(state.rich.unlink, user)
    except (httpx.HTTPError, OSError) as error:
        log.warning("Could not remove old caregiver menu (%s)", type(error).__name__)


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
        if not user_id or event["type"] not in {"follow", "message", "postback"}:
            continue
        membership = state.families.membership(user_id)
        if not membership:
            if command == "/caregiver":
                family = state.families.register(user_id)
                membership = (family, "caregiver")
                command = "/menu"
                event = {**event, "message": {"type": "text", "text": command}}
            elif re.fullmatch(r"[0-9a-f]{10}", command):
                async with state.pairing_lock:
                    family = state.families.join(user_id, command)
                    if family:
                        current = session(state, family)
                        await asyncio.to_thread(assign_patient, current.bot, user_id)
                        background.add_task(reply, state, event, current.bot.patient_menu())
                    else:
                        background.add_task(reply, state, event, {"type": "text", "text":
                            "配對碼無效或已過期。 Invalid code. Ask your caregiver for a new one."})
                continue
            elif command == "/patient":
                background.add_task(reply, state, event, {"type": "text", "text":
                    "請貼上照顧者提供的配對碼。 Paste the code from your caregiver’s Family menu."})
                continue
            else:
                background.add_task(reply, state, event, welcome())
                continue
        family, role = membership
        current = session(state, family)
        if re.fullmatch(r"[0-9a-f]{10}", command) or command in {"/family", "/roles", "/caregiver", "/patient"}:
            background.add_task(reply, state, event, pairing_card(bool(current.bot.patient), role))
            continue
        if command == "/invite" and role == "caregiver":
            code = state.families.invite(user_id)
            if code:
                msg = (f"{code}\n請私下傳給長者，讓對方選擇長者並貼上此碼。15 分鐘內有效。"
                       "\nShare privately. Ask the other person to choose Patient and paste the code within 15 minutes.")
                result = card("邀請長者 · Invite patient", [text_line(msg)], [
                    {"type": "clipboard", "label": "複製 · Copy code", "clipboardText": code}])
            else:
                result = pairing_card(True, role)
            background.add_task(reply, state, event, result)
            continue
        if command == "/change-role":
            nonce = state.families.request_leave(user_id)
            result = card("變更配對 · Change pairing", [
                text_line("確認後會解除目前配對並回到角色選擇。照顧者帳號保留原藥單。"),
                text_line("Confirm to end this pairing and choose a role again. The prescription stays with the original caregiver.")
            ], [{"type": "postback", "label": "確認 · Confirm", "data": f"leave={nonce}"},
                message_action("返回 · Back", "/family")])
            background.add_task(reply, state, event, result)
            continue
        data = event.get("postback", {}).get("data", "")
        if re.fullmatch(r"leave=[0-9a-f]{24}", data):
            async with state.pairing_lock, current.intake_lock:
                left = await asyncio.to_thread(leave_pairing, current, user_id, data[6:], role)
            result = welcome() if left else pairing_card(bool(current.bot.patient), role)
            background.add_task(reply, state, event, result)
            if left and role == "caregiver":
                background.add_task(unlink_menu, state, user_id)
            continue
        if command == "/test":
            if user_id == current.bot.patient and (not current.bot.schedule or current.bot.sharing_paused):
                background.add_task(reply, state, event, {"type": "text", "text":
                    "尚無核准藥單。 Your caregiver needs to approve a prescription first."})
            elif user_id == current.bot.patient and not current.bot.times:
                await asyncio.to_thread(
                    current.bot.queue_test, user_id, event.get("webhookEventId"), datetime.now(TAIPEI)
                )
            elif user_id:
                text = ("Scheduled reminders are on. Ask the caregiver to switch to test mode from Set reminder times."
                        if user_id == current.bot.patient else
                        "請從已設定的長者帳號傳送 /test。\nSend /test from the configured patient account.")
                background.add_task(reply, state, event, {"type": "text", "text": text})
            continue
        if user_id == current.bot.caregiver:
            background.add_task(caregiver_input, current, event)
            if event["type"] == "follow" or command in {"/menu", "/start", "/en", "/zh"}:
                background.add_task(link_menu, state, user_id)
        elif source.get("userId") == current.bot.patient and (
            event["type"] == "follow" or command in {"/menu", "/start", "/en", "/zh"} or re.fullmatch(r"/meds(?: [0-9]{1,4})?", command)
        ):
            background.add_task(patient_menu, current, event, command)
        elif event["type"] == "postback":
            await asyncio.to_thread(current.bot.confirm, source.get("userId"), event["postback"]["data"])
    return Response(content='{"ok":true}', media_type="application/json",
                    headers={"X-Line-Bot-Edition": "pairing-v1"})
