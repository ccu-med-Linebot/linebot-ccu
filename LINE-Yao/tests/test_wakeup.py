"""A free Render instance sleeps when idle; whatever wakes it must not lose work."""

import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import line_bot
from conftest import CAREGIVER, PATIENT, fixture_schedule, make_bot, make_family, png
from f1_prepare.vlm import RawDrug
from line_bot import TAIPEI


@pytest.fixture
def app_env(tmp_path, monkeypatch, store):
    for key, value in {"LOCAL_DB": str(tmp_path), "LINE_CHANNEL_SECRET": "test", "LINE_CHANNEL_ACCESS_TOKEN": "test",
                       "PUBLIC_BASE_URL": "https://bot.example", "SCHEDULER": "cloud", "TICK_TOKEN": "tick"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(line_bot, "make_store", lambda: store)
    monkeypatch.setattr(line_bot, "link_menu", lambda *_: None)
    calls = {"push": [], "reply": [], "loading": [], "reply_ok": True}
    monkeypatch.setattr(line_bot.Bot, "push", lambda bot, user, message, key: calls["push"].append((user, key, message)))

    async def reply(state, event, result):
        calls["reply"].append(result)
        return calls["reply_ok"]

    async def loading(state, user):
        calls["loading"].append(user)

    monkeypatch.setattr(line_bot, "start_loading", loading)

    monkeypatch.setattr(line_bot, "reply", reply)
    return calls


def post(client, *events):
    body = json.dumps({"events": list(events)}).encode()
    signature = base64.b64encode(hmac.digest(b"test", body, hashlib.sha256)).decode()
    assert client.post("/line/webhook", headers={"x-line-signature": signature}, content=body).status_code == 200


def test_waking_up_sends_the_reminder_that_came_due_while_asleep(store, app_env, monkeypatch):
    schedule = fixture_schedule(drugs=1)
    schedule.drugs[0].slots = ["morning"]
    family = make_family(store, schedule)
    now = datetime.now(TAIPEI)
    due = (now - timedelta(minutes=20)).replace(second=0, microsecond=0)
    if due.date() != now.date():
        pytest.skip("too close to midnight for this scenario")
    bot = make_bot(store, family, times={"morning": due.time()})
    store.update(family, {"reminder_settings": json.dumps({"times": {"morning": f"{due:%H:%M}"}, "enabled": True}),
                          "reminders_from": (due - timedelta(hours=1)).isoformat()})
    del bot
    with TestClient(line_bot.app):
        pass  # startup alone runs the catch-up
    assert [(user, key.rsplit("/", 1)[-1]) for user, key, _ in app_env["push"]] == [(PATIENT, "reminder")]
    assert "延遲" in str(app_env["push"][0][2])  # marked late


def test_redelivered_events_are_handled_once(store, app_env):
    with TestClient(line_bot.app) as client:
        event = {"type": "message", "source": {"type": "user", "userId": CAREGIVER}, "replyToken": "r",
                 "webhookEventId": "01JREDELIVERED", "deliveryContext": {"isRedelivery": False},
                 "message": {"type": "text", "text": "/caregiver"}}
        post(client, event)
        post(client, {**event, "deliveryContext": {"isRedelivery": True}})
    assert store.membership(CAREGIVER) is not None
    assert len(app_env["reply"]) == 1


@pytest.mark.parametrize("reply_ok", [True, False])
def test_label_photo_shows_loading_then_replies_with_the_reading(store, app_env, monkeypatch, reply_ok):
    family = make_family(store)
    app_env["reply_ok"] = reply_ok
    monkeypatch.setattr("line_intake.vlm.mode", lambda: "gemini")
    monkeypatch.setattr("line_intake.CaregiverIntake.download", lambda self, _: png())
    monkeypatch.setattr("line_intake.vlm.extract_drugs", lambda _: [
        RawDrug(name="Mock", pills_per_dose=1, slots=["morning"], meal="after", color=None, shape=None)])
    store.update(family, {"mode": "label"})
    with TestClient(line_bot.app) as client:
        post(client, {"type": "message", "source": {"type": "user", "userId": CAREGIVER}, "replyToken": "r",
                      "message": {"type": "image", "id": "555", "contentProvider": {"type": "line"}}})
    assert app_env["loading"] == [CAREGIVER]  # free typing animation instead of a text reply
    assert len(app_env["reply"]) == 1 and "Mock" in str(app_env["reply"][0])
    to_caregiver = [key for user, key, _ in app_env["push"] if user == CAREGIVER]
    # The result is pushed (a paid message) only when the reply token no longer works.
    assert to_caregiver == ([] if reply_ok else ["intake/555"])


def test_tick_accepts_get_and_post_with_the_token(store, app_env):
    make_family(store)
    with TestClient(line_bot.app) as client:
        assert client.get("/tasks/tick").status_code == 403
        assert client.get("/tasks/tick", headers={"x-tick-token": "tick"}).status_code == 200
        assert client.post("/tasks/tick", headers={"x-tick-token": "tick"}).json() == {"families": 1}


def test_scheduled_tick_waits_for_a_catch_up_in_progress_instead_of_skipping(store):
    import asyncio
    from types import SimpleNamespace

    make_family(store)

    async def scenario():
        state = SimpleNamespace(store=store, sessions={}, secret=b"test", token="test", tick_lock=asyncio.Lock(),
                                last_tick=datetime(2000, 1, 1, tzinfo=TAIPEI), last_purge=datetime(2000, 1, 1, tzinfo=TAIPEI))
        now = datetime.now(TAIPEI)
        async with state.tick_lock:  # a wake-up catch-up is running
            assert await line_bot.tick_all(state, now, wait=False) is None  # another catch-up just skips
            scheduled = asyncio.create_task(line_bot.tick_all(state, now))
            await asyncio.sleep(0.05)
            assert not scheduled.done()  # cron's call waits rather than reporting 0
        return await scheduled

    assert asyncio.run(scenario()) == 1


def test_approval_reaches_the_patient_in_the_same_request(store, app_env):
    from line_intake import CaregiverIntake
    family = make_family(store)
    schedule = fixture_schedule(drugs=1)
    schedule.approved = False
    for drug in schedule.drugs:
        store.put_photo(family, schedule.schedule_id, drug.drug_id, png())
    store.update(family, {"draft": schedule.model_dump_json(),
                          "row_confirmed": json.dumps([d.drug_id for d in schedule.drugs])})
    with TestClient(line_bot.app) as client:
        app_env["push"].clear()  # ignore anything sent at startup
        post(client, {"type": "postback", "source": {"type": "user", "userId": CAREGIVER}, "replyToken": "r",
                      "postback": {"data": f"approve={schedule.schedule_id}:{schedule.version}"}})
        assert CaregiverIntake(line_bot.session(line_bot.app.state, family).bot).draft() is None
    to_patient = [(key, message) for user, key, message in app_env["push"] if user == PATIENT]
    assert to_patient and "/medicines/medicines/" in to_patient[0][0]
    assert "照顧者已更新藥單" in str(to_patient[0][1])


def test_healthz_reports_version_and_cron(store, app_env, monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "0123456789abcdef")
    with TestClient(line_bot.app) as client:
        before = client.get("/healthz").json()
        assert before["ok"] and before["commit"] == "0123456"
        assert before["last_scheduled_tick_seconds_ago"] is None
        client.post("/tasks/tick", headers={"x-tick-token": "tick"})
        after = client.get("/healthz").json()
    assert after["last_scheduled_tick_seconds_ago"] == 0 and after["last_tick_seconds_ago"] == 0
