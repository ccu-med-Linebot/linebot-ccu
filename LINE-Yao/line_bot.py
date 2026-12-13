"""LINE medication reminders for independently paired families (one caregiver, one patient each)."""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from threading import Lock
from time import time as unix_time
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import Response

from contract.schema import SLOTS, Schedule
from line_intake import CaregiverIntake, thumbnail
from line_menu import RichMenu, card, message_action, text_line
from line_store import make_store

ROOT = Path(__file__).resolve().parent
TAIPEI = timezone(timedelta(hours=8), "Asia/Taipei")
SLOT_NAMES = {"morning": "早上", "noon": "中午", "evening": "晚上", "bedtime": "睡前"}
# After downtime, a reminder that came due within this window is still sent (marked late).
CATCH_UP = timedelta(hours=6)
LATE_AFTER = timedelta(minutes=2)
log = logging.getLogger(__name__)


def taipei_now():
    return datetime.now(TAIPEI)


class Bot:
    """One family's reminders. All state lives in `store`; this object only caches it."""

    def __init__(self, store, family, secret, token, *, default_times=None, test_only=True, delay=30,
                 public_url=None, now=taipei_now):
        if not 1 <= delay <= 1440:
            raise ValueError("LINE_ALERT_MINUTES must be between 1 and 1440.")
        self.store, self.family = store, family
        self.secret, self.token = secret.encode(), token
        self.delay = timedelta(minutes=delay)
        self.public_url = (public_url or "").rstrip("/") or None
        self.now = now
        self.schedule_lock = Lock()
        self.update_retry_after = 0
        self.languages = {}
        members = store.members(family)
        self.patient, self.caregiver = members.get("patient"), members.get("caregiver")
        self.planned_times = dict(default_times or {})
        self.times = {} if test_only else dict(self.planned_times)
        self.schedule = None
        self.sharing_paused = False
        if active := store.get(family, "active"):
            self.set_schedule(Schedule.model_validate_json(active))
        self.sharing_paused = store.get(family, "sharing_paused") == "1"
        if settings := store.get(family, "reminder_settings"):
            settings = json.loads(settings)
            self.planned_times = {slot: time.fromisoformat(value) for slot, value in settings["times"].items()}
            self.times = self.planned_times if settings["enabled"] else {}

    @property
    def patient_key(self):
        return self.family

    def set_schedule(self, schedule):
        if schedule is not None and (not schedule.approved or not schedule.drugs or any(
            not drug.slots or drug.pills_per_dose is None for drug in schedule.drugs
        )):
            raise ValueError("Use an approved schedule with complete doses and slots.")
        self.schedule = schedule

    def start_reminders_now(self):
        """Reminders before this moment are never created, so a newly set time never fires backwards."""
        self.store.update(self.family, {"reminders_from": self.now().isoformat()})

    def reminders_from(self):
        value = self.store.get(self.family, "reminders_from")
        return datetime.fromisoformat(value) if value else datetime(2000, 1, 1, tzinfo=TAIPEI)

    # Language

    def set_language(self, user, language):
        self.store.set_language(user, language)
        self.languages[user] = language

    def english(self, user):
        if user and user not in self.languages:
            self.languages[user] = self.store.language(user)
        return self.languages.get(user) == "en"

    # Patient cards

    def patient_menu(self):
        if self.english(self.patient):
            actions = [message_action("Send test reminder", "/test")] if not self.times else []
            return card("Medication reminders", [text_line("Use the Taken button after taking your medication.")],
                        [message_action("Current medicines", "/meds"), *actions, message_action("Pairing & role", "/family"), message_action("繁體中文", "/zh")])
        actions = [message_action("測試提醒", "/test")] if not self.times else []
        return card("用藥提醒", [text_line("服藥後請點選「已服藥」。")],
                    [message_action("目前藥單", "/meds"), *actions, message_action("配對與角色", "/family"), message_action("English", "/en")])

    UPDATE_NOTICES = {
        "times": ("照顧者已更新提醒時間。", "Your caregiver updated the reminder times."),
        "photo": ("照顧者已更新藥品照片。", "Your caregiver updated a pill photo."),
        "paired": ("已與照顧者配對，以下是目前藥單。", "You are paired with your caregiver. Here are your medicines."),
        "medicines": ("照顧者已更新藥單。", "Your caregiver updated your medicines."),
    }

    def current_medicines(self, page=0, *, notice=None):
        schedule = self.schedule
        english = self.english(self.patient)
        title = "Current medicines" if english else "目前藥單"
        if not schedule or self.sharing_paused:
            return card(title, [text_line("Waiting for caregiver approval." if english else "等待照顧者核准藥單。")])
        page = min(page, (len(schedule.drugs) - 1) // 3)
        drugs = schedule.drugs[page*3:page*3+3]
        photos = self.photo_urls(schedule.schedule_id, [d.drug_id for d in drugs])
        meals = {"before": ("飯前", "Before food"), "after": ("飯後", "After food"),
                 "none": ("不限用餐", "No meal restriction")}
        body = [text_line(self.UPDATE_NOTICES[notice][int(english)], bold=True, color="#177668")] if notice else []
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
        revision = self.store.get(self.family, "patient_update")
        if not revision:
            return
        try:
            kind = revision.split("/", 1)[0]
            notice = kind if kind in self.UPDATE_NOTICES else "medicines"
            self.push(self.patient, self.current_medicines(notice=notice),
                      f"{self.patient}/medicines/{revision}")
        except httpx.HTTPError as error:
            self.update_retry_after = now.timestamp() + 60
            log.warning("Patient update pending (%s)", type(error).__name__)
            return
        if self.store.get(self.family, "patient_update") == revision:
            self.store.update(self.family, delete=("patient_update",))

    def share_update(self, revision=None):
        """Queue the medicine card for the patient. The revision's prefix (times/, photo/, paired/) says why."""
        self.store.update(self.family, {"patient_update": revision or f"medicines/{uuid4()}"})

    # Reminders

    def queue_test(self, user, event_id, now):
        if not event_id:
            return
        dose_id = str(uuid5(NAMESPACE_URL, f"line-test/{event_id}"))
        with self.schedule_lock:
            if not self.schedule or self.sharing_paused or self.times or user != self.patient:
                return
            slot = next(slot for slot in SLOTS if any(slot in drug.slots for drug in self.schedule.drugs))
            self.store.add_dose(self.family, dose_id, slot, now.isoformat())

    def push(self, user, message, key):
        response = httpx.post(
            "https://api.line.me/v2/bot/message/push",
            headers={"Authorization": f"Bearer {self.token}", "X-Line-Retry-Key": str(uuid5(NAMESPACE_URL, key))},
            json={"to": user, "messages": message if isinstance(message, list) else [message]}, timeout=8,
        )
        if response.status_code == 429:
            log.warning("LINE refused a push: monthly message limit reached or rate limited")
        if response.status_code != 409 or not response.headers.get("x-line-accepted-request-id"):
            response.raise_for_status()

    def tick(self, now):
        with self.schedule_lock:
            if self.caregiver:
                self.deliver_taken_notices()
            if self.patient and self.schedule and not self.sharing_paused:
                self.deliver_update(now)
                self._tick(now)

    def scheduled_id(self, due, slot):
        day_key = f"{self.patient}/{self.schedule.schedule_id}/{due.date()}/{slot}"
        return str(uuid5(NAMESPACE_URL, f"{day_key}/{due:%H:%M}"))

    def revise_pending_times(self, times):
        if not self.patient or not self.schedule or self.times == times:
            return
        for dose in self.store.doses(self.family, confirmed=False, alerted=False, cancelled=False):
            due = datetime.fromisoformat(dose["due"])
            scheduled = dose["id"] == self.scheduled_id(due, dose["slot"])
            if scheduled and times.get(dose["slot"]) == due.time():
                continue
            if scheduled or not dose["reminded"]:
                self.store.update_dose(self.family, dose["id"], {"cancelled": True})

    def previous_confirmed_time(self, slot, due):
        start = datetime.combine(due.date(), time.min, TAIPEI)
        for dose in reversed(self.store.doses(self.family, slot=slot, confirmed=True)):
            earlier = datetime.fromisoformat(dose["due"])
            if start <= earlier < due and dose["id"] == self.scheduled_id(earlier, slot):
                return earlier
        return None

    def _tick(self, now):
        start = self.reminders_from()
        for slot, clock in self.times.items():
            if not any(slot in drug.slots for drug in self.schedule.drugs):
                continue
            for day in (now.date() - timedelta(days=1), now.date()):
                due = datetime.combine(day, clock, TAIPEI)
                # LATE_AFTER of grace: a time saved during its own minute (18:44 at 18:44:16) still fires.
                if start - LATE_AFTER < due <= now < due + CATCH_UP:
                    self.store.revive_dose(self.family, self.scheduled_id(due, slot), slot, due.isoformat())
        for dose in self.store.doses(self.family, confirmed=False, alerted=False, cancelled=False):
            dose_id, slot, due = dose["id"], dose["slot"], datetime.fromisoformat(dose["due"])
            try:
                if not dose["reminded"]:
                    previous = (self.previous_confirmed_time(slot, due)
                                if dose_id == self.scheduled_id(due, slot) else None)
                    late = now >= due + LATE_AFTER
                    self.push(self.patient, self.reminder(slot, dose_id, previous=previous, late=late and due),
                              f"{dose_id}/reminder")
                    self.store.update_dose(self.family, dose_id, {"reminded": True})
                if now >= due + self.delay:
                    # Recheck: the patient may have tapped Taken while the reminder was being sent.
                    if self.store.update_dose(self.family, dose_id, {"alerted": True},
                                              require={"confirmed": False, "alerted": False}):
                        self.push(self.caregiver, self.alert(due), f"{dose_id}/alert")
            except httpx.HTTPError as error:
                if now >= due + self.delay:
                    self.store.update_dose(self.family, dose_id, {"alerted": False})
                log.warning("LINE delivery failed (%s)", type(error).__name__)

    def slot_label(self, slot, english):
        return slot.capitalize() if english else SLOT_NAMES[slot]

    def reminder(self, slot, dose_id, *, previous=None, late=None):
        english = self.english(self.patient)
        drugs = [drug for drug in self.schedule.drugs if slot in drug.slots]
        if english:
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
        notes = []
        if late:
            notes.append(text_line(f"This reminder was due at {late:%H:%M}." if english
                                   else f"此提醒原定 {late:%H:%M}，延遲送出。", bold=True, color="#87490B"))
        if previous:
            notes.append(text_line(f"The {previous:%H:%M} reminder for this slot was already confirmed today."
                                   if english else f"今天此時段 {previous:%H:%M} 的提醒已確認。", bold=True))
        photos = self.photo_urls(self.schedule.schedule_id, [drug.drug_id for drug in drugs])
        taken = {"type": "postback", "label": label, "data": f"confirm={dose_id}", "displayText": label}
        if len(drugs) <= 3:
            body = list(notes)
            for drug, line in zip(drugs, lines):
                if body:
                    body.append({"type": "separator", "color": "#DCEBE6"})
                body.append(text_line(line, bold=True, size="lg"))
                if url := photos.get(drug.drug_id):
                    body.append({"type": "image", "url": url, "size": "full",
                                 "aspectRatio": "4:3", "aspectMode": "fit", "backgroundColor": "#ECF5F2"})
            return card(title, body, [taken])
        # Many medicines: one bubble per medicine, then a final bubble with the Taken button.
        bubbles = []
        for index, (drug, line) in enumerate(zip(drugs, lines), 1):
            body = [text_line(f"{index}/{len(drugs)}", color="#42635D"), text_line(line, bold=True, size="lg")]
            if url := photos.get(drug.drug_id):
                body.append({"type": "image", "url": url, "size": "full", "aspectRatio": "4:3",
                             "aspectMode": "fit", "backgroundColor": "#ECF5F2"})
            bubbles.append(card(title, body)["contents"])
        summary = [*notes, text_line(("Take all medicines above, then tap Taken." if english
                                      else "請服用以上全部藥品，再點選「已服藥」。"), bold=True)]
        bubbles.append(card(title, summary, [taken])["contents"])
        return {"type": "flex", "altText": title, "contents": {"type": "carousel", "contents": bubbles}}

    # Photos

    def photo_signature(self, schedule_id, drug_id, expires, digest):
        payload = f"pill-photo/{self.family}/{schedule_id}/{drug_id}/{expires}/{digest}".encode()
        return hmac.digest(self.secret, payload, "sha256").hex()

    def base_url(self):
        if self.public_url:
            return self.public_url
        # Local development: reuse the HTTPS tunnel registered as the LINE webhook.
        try:
            response = httpx.get("https://api.line.me/v2/bot/channel/webhook/endpoint",
                                 headers={"Authorization": f"Bearer {self.token}"}, timeout=4)
            response.raise_for_status()
            endpoint = urlsplit(response.json()["endpoint"])
        except (httpx.HTTPError, ValueError, KeyError):
            log.warning("Cannot resolve the LINE photo URL")
            return None
        if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username or endpoint.password:
            return None
        return f"https://{endpoint.netloc}"

    def photo_urls(self, schedule_id, drug_ids):
        saved = {drug_id: meta for drug_id, meta in self.store.photos(self.family, schedule_id).items()
                 if drug_id in drug_ids}
        if not saved or not (base := self.base_url()):
            return {}
        expires = int(unix_time()) + 86400
        return {
            drug_id: f"{base}/line/photos/{self.family}/{schedule_id}/{drug_id}"
                     f"?expires={expires}&signature={self.photo_signature(schedule_id, drug_id, expires, meta['sha256'])}"
            for drug_id, meta in saved.items()
        }

    def read_photo(self, schedule_id, drug_id, expires, signature):
        now = int(unix_time())
        if not now < expires <= now + 86400 or not re.fullmatch(r"[0-9a-f]{64}", signature):
            return None
        image = self.store.get_photo(self.family, schedule_id, drug_id)
        if image is None:
            return None
        digest = hashlib.sha256(image).hexdigest()
        if not hmac.compare_digest(signature, self.photo_signature(schedule_id, drug_id, expires, digest)):
            return None
        try:
            return thumbnail(image)
        except ValueError:
            return None

    # Confirmation and alerts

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
        """Record Taken. Returns the reply for the patient, or None when the tap is not a reminder."""
        if user != self.patient or not data.startswith("confirm="):
            return None
        dose_id = data.removeprefix("confirm=")
        dose = self.store.dose(self.family, dose_id)
        if not dose or not dose["reminded"]:
            return None
        english = self.english(self.patient)
        due = datetime.fromisoformat(dose["due"])
        when = f"{self.slot_label(dose['slot'], english)} {due:%H:%M}"
        if dose["cancelled"]:
            return {"type": "text", "text": "This reminder was replaced. Please use the latest reminder card."
                    if english else "這則提醒已更新，請使用最新的提醒卡片。"}
        if dose["confirmed"]:
            return {"type": "text", "text": f"Already recorded · {when}" if english else f"已記錄過 · {when}"}
        now = self.now()
        if not self.store.update_dose(self.family, dose_id,
                                      {"confirmed": True, "confirmed_at": now.isoformat(), "notified": False},
                                      require={"confirmed": False, "cancelled": False}):
            return None
        self.notify_taken(self.store.dose(self.family, dose_id))
        return {"type": "text", "text": f"Recorded ✓ {when}" if english else f"已記錄 ✓ {when}"}

    def taken_card(self, dose):
        english = self.english(self.caregiver)
        due = datetime.fromisoformat(dose["due"])
        taken = datetime.fromisoformat(dose["confirmed_at"]) if dose["confirmed_at"] else self.now()
        when = f"{self.slot_label(dose['slot'], english)} {due:%m/%d %H:%M}"
        if dose["alerted"]:
            return card("Taken late" if english else "已補服藥", [text_line(
                f"{when} dose confirmed at {taken:%H:%M}." if english else f"{when} 的藥已於 {taken:%H:%M} 確認服用。",
                bold=True)])
        return card("✓ Taken" if english else "✓ 已服藥", [text_line(
            f"{when} · confirmed at {taken:%H:%M}" if english else f"{when} · {taken:%H:%M} 回報已服藥", bold=True)])

    def notify_taken(self, dose):
        """Tell the caregiver the patient tapped Taken. A failed push is retried by the next tick."""
        if not dose or not self.caregiver:
            return
        try:
            self.push(self.caregiver, self.taken_card(dose), f"{dose['id']}/taken")
        except httpx.HTTPError as error:
            log.warning("Taken notice for the caregiver is pending (%s)", type(error).__name__)
            return
        self.store.update_dose(self.family, dose["id"], {"notified": True})

    def deliver_taken_notices(self):
        for dose in self.store.doses(self.family, confirmed=True, notified=False):
            self.notify_taken(dose)


def slot_times():
    times = json.loads(os.environ.get("LINE_SLOT_TIMES") or
                       (ROOT / "f2_check/slot_times.json").read_text(encoding="utf-8"))
    if not times or not times.keys() <= set(SLOTS) or any(
        not re.fullmatch(r"[0-9]{2}:[0-9]{2}", value) for value in times.values()
    ):
        raise ValueError("LINE_SLOT_TIMES must map slot names to HH:MM.")
    return {slot: time.fromisoformat(value) for slot, value in times.items()}


def session(state, family):
    if family not in state.sessions:
        bot = Bot(state.store, family, state.secret.decode(), state.token,
                  default_times=slot_times(), test_only=os.environ.get("LINE_TEST_ONLY") == "1",
                  delay=int(os.environ.get("LINE_ALERT_MINUTES", "30")),
                  public_url=os.environ.get("PUBLIC_BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL"))
        state.sessions[family] = SimpleNamespace(bot=bot, intake=CaregiverIntake(bot),
                                                intake_lock=asyncio.Lock(), token=state.token, store=state.store)
    return state.sessions[family]


async def tick_all(state, now, *, wait=True):
    """Send due reminders and alerts for every family; returns how many families were checked.

    Runs never overlap. A scheduled call (wait=True) waits for a run in progress and then runs;
    an opportunistic wake-up catch-up (wait=False) skips instead and returns None.
    """
    if not wait and state.tick_lock.locked():
        return None
    async with state.tick_lock:
        families = await asyncio.to_thread(state.store.families)
        sessions = [session(state, family) for family in families]
        await asyncio.gather(*(asyncio.to_thread(s.bot.tick, now) for s in sessions))
        state.last_tick = now
        if now - state.last_purge > timedelta(hours=1):
            await asyncio.to_thread(state.store.purge_receipts)
            state.last_purge = now
        return len(sessions)


async def catch_up(state):
    """A free Render instance sleeps when idle. Whatever request wakes it also sends overdue reminders."""
    now = taipei_now()
    if now - state.last_tick < timedelta(seconds=55):
        return
    try:
        await tick_all(state, now, wait=False)
    except Exception:
        log.exception("Reminder catch-up failed")


@asynccontextmanager
async def lifespan(app):
    load_dotenv(ROOT / ".env")
    state = app.state
    state.secret = os.environ["LINE_CHANNEL_SECRET"].encode()
    state.token = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
    if not state.secret or not state.token:
        raise ValueError("Set LINE channel credentials.")
    state.store = make_store()
    state.sessions = {}
    state.pairing_lock = asyncio.Lock()
    state.rich = RichMenu(state.token)
    state.tick_lock = asyncio.Lock()
    state.last_tick = state.last_purge = state.last_scheduled_tick = datetime(2000, 1, 1, tzinfo=TAIPEI)
    stop = asyncio.Event()

    async def local_scheduler():
        # Hosted deployments set SCHEDULER=cloud: cron-job.org calls /tasks/tick every minute,
        # and any request that wakes a sleeping instance runs catch_up() as well.
        while not stop.is_set():
            try:
                await tick_all(state, taipei_now())
            except Exception:
                log.exception("Reminder check failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                pass

    async def refresh_caregiver_menus():
        for family in await asyncio.to_thread(state.store.families):
            await asyncio.to_thread(link_menu, state, session(state, family).bot.caregiver)

    tasks = [asyncio.create_task(refresh_caregiver_menus())]
    if os.environ.get("SCHEDULER", "local") == "local":
        tasks.append(asyncio.create_task(local_scheduler()))
    else:
        tasks.append(asyncio.create_task(catch_up(state)))  # just woke up: send anything overdue
    try:
        yield
    finally:
        stop.set()
        tasks[0].cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/healthz")
def healthz(request: Request):
    """Liveness, plus enough to tell from outside which version runs and whether cron-job.org gets through."""
    state, now = request.app.state, taipei_now()

    def age(when):
        return None if when is None or when.year == 2000 else round((now - when).total_seconds())

    return {"ok": True, "commit": (os.environ.get("RENDER_GIT_COMMIT") or "")[:7] or None,
            "last_tick_seconds_ago": age(getattr(state, "last_tick", None)),
            "last_scheduled_tick_seconds_ago": age(getattr(state, "last_scheduled_tick", None))}


@app.api_route("/tasks/tick", methods=["GET", "POST"])
async def scheduled_tick(request: Request):
    """cron-job.org calls this every minute. It sends due reminders and keeps a free instance awake."""
    expected = os.environ.get("TICK_TOKEN", "")
    given = request.headers.get("x-tick-token", "")
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(403)
    count = await tick_all(request.app.state, taipei_now())
    request.app.state.last_scheduled_tick = taipei_now()
    return {"families": count}


@app.get("/line/photos/{family}/{schedule_id}/{drug_id}")
def family_photo(request: Request, family: str, schedule_id: str, drug_id: str, expires: int, signature: str):
    state = request.app.state
    if not re.fullmatch(r"[0-9a-f]{32}", family) or "caregiver" not in state.store.members(family):
        raise HTTPException(404)
    image = session(state, family).bot.read_photo(schedule_id, drug_id, expires, signature)
    if image is None:
        raise HTTPException(404)
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


def link_menu(state, user):
    member = state.store.membership(user)
    if not member or member[1] != "caregiver":
        return
    try:
        state.rich.link(user)
    except (httpx.HTTPError, OSError) as error:
        log.warning("Rich menu unavailable (%s)", type(error).__name__)


def welcome():
    return card("歡迎 · Welcome", [text_line("請選擇你的角色。 Choose your role.")], [
        message_action("照顧者 · Caregiver", "/caregiver"), message_action("長者 · Patient", "/patient")])


def reading_label(intake, event):
    return event.get("message", {}).get("type") == "image" and (intake.read("mode") or "") in {"label", "add-label"}


async def start_loading(state, user):
    """LINE's typing animation while a label is read. Free, and it keeps the reply token for the result."""
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            await client.post("https://api.line.me/v2/bot/chat/loading/start",
                              headers={"Authorization": f"Bearer {state.token}"},
                              json={"chatId": user, "loadingSeconds": 60})
    except httpx.HTTPError as error:
        log.warning("Loading animation unavailable (%s)", type(error).__name__)


async def caregiver_input(state, event):
    try:
        if await asyncio.to_thread(reading_label, state.intake, event):
            await start_loading(state, event["source"]["userId"])
        async with state.intake_lock:
            member = state.store.membership(event["source"]["userId"])
            if member != (state.bot.family, "caregiver"):
                return
            result = await asyncio.to_thread(state.intake.handle, event)
        if result and not await reply(state, event, result) and event.get("message", {}).get("type") == "image":
            # A slow read can outlive the reply token; only then spend a push message.
            await asyncio.to_thread(state.bot.push, state.bot.caregiver, result, f"intake/{event['message']['id']}")
        # An approval, new reminder times or a time set for "now" reach the patient right away.
        await asyncio.to_thread(state.bot.tick, taipei_now())
    except httpx.HTTPError as error:
        log.warning("Caregiver request failed (%s)", type(error).__name__)
    except Exception:
        log.exception("Caregiver request failed")


async def reply(state, event, result):
    """Answer with the event's reply token (free, unlike a push). True if LINE accepted it."""
    if not (reply_token := event.get("replyToken")):
        return False
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.post(
                "https://api.line.me/v2/bot/message/reply",
                headers={"Authorization": f"Bearer {state.token}"},
                json={"replyToken": reply_token, "messages": [result]},
            )
    except httpx.HTTPError as error:
        log.warning("LINE reply failed (%s)", type(error).__name__)
        return False
    if response.is_error:
        log.warning("LINE reply failed (HTTP %s)", response.status_code)
    return response.is_success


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
    await reply(state, event, result)


async def patient_taken(state, event):
    result = await asyncio.to_thread(state.bot.confirm, event["source"].get("userId"), event["postback"]["data"])
    if result:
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
    with bot.schedule_lock:
        bot.store.cancel_open_doses(bot.family)
        bot.patient = user
        bot.start_reminders_now()
        if bot.schedule and not bot.sharing_paused:
            bot.share_update(f"paired/{uuid4()}")


def leave_pairing(current, user, nonce, role):
    bot = current.bot
    with bot.schedule_lock:
        if not current.store.leave(user, nonce, bot.family, role):
            return False
        bot.patient = None
        if bot.schedule:
            bot.store.update(bot.family, {"sharing_paused": "1"})
            bot.sharing_paused = True
        return True


async def unlink_menu(state, user):
    member = state.store.membership(user)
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
    background.add_task(catch_up, state)
    for event in json.loads(body).get("events", []):
        source = event.get("source", {})
        if source.get("type") != "user" or event.get("mode") == "standby":
            continue
        # LINE redelivers events a sleeping instance did not answer in time; handle each one once.
        if (event_id := event.get("webhookEventId")) and not await asyncio.to_thread(
                state.store.add_receipt, "_events", event_id):
            continue
        user_id = source.get("userId")
        command = (event["message"].get("text") or "").strip().lower() if event["type"] == "message" else ""
        if command == "/id":
            if user_id:
                background.add_task(reply, state, event, {"type": "text", "text": user_id})
            continue
        if not user_id or event["type"] not in {"follow", "message", "postback"}:
            continue
        membership = await asyncio.to_thread(state.store.membership, user_id)
        if not membership:
            if command == "/caregiver":
                family = await asyncio.to_thread(state.store.register, user_id)
                membership = (family, "caregiver")
                command = "/menu"
                event = {**event, "message": {"type": "text", "text": command}}
            elif re.fullmatch(r"[0-9a-f]{10}", command):
                async with state.pairing_lock:
                    family = await asyncio.to_thread(state.store.join, user_id, command)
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
            code = await asyncio.to_thread(state.store.invite, user_id)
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
            nonce = await asyncio.to_thread(state.store.request_leave, user_id)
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
                    current.bot.queue_test, user_id, event.get("webhookEventId"), taipei_now()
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
        elif user_id == current.bot.patient and (
            event["type"] == "follow" or command in {"/menu", "/start", "/en", "/zh"} or re.fullmatch(r"/meds(?: [0-9]{1,4})?", command)
        ):
            background.add_task(patient_menu, current, event, command)
        elif event["type"] == "postback":
            background.add_task(patient_taken, current, event)
    return Response(content='{"ok":true}', media_type="application/json",
                    headers={"X-Line-Bot-Edition": "cloud-v1"})
