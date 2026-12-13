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
    calls = {"push": [], "reply": []}
    monkeypatch.setattr(line_bot.Bot, "push", lambda bot, user, message, key: calls["push"].append((user, key, message)))

    async def reply(state, event, result):
        calls["reply"].append(result)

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


def test_label_photo_gets_an_instant_reply_then_the_reading(store, app_env, monkeypatch):
    family = make_family(store)
    monkeypatch.setattr("line_intake.vlm.mode", lambda: "gemini")
    monkeypatch.setattr("line_intake.CaregiverIntake.download", lambda self, _: png())
    monkeypatch.setattr("line_intake.vlm.extract_drugs", lambda _: [
        RawDrug(name="Mock", pills_per_dose=1, slots=["morning"], meal="after", color=None, shape=None)])
    store.update(family, {"mode": "label"})
    with TestClient(line_bot.app) as client:
        post(client, {"type": "message", "source": {"type": "user", "userId": CAREGIVER}, "replyToken": "r",
                      "message": {"type": "image", "id": "555", "contentProvider": {"type": "line"}}})
    assert "正在讀取" in app_env["reply"][0]["text"]
    user, key, result = app_env["push"][-1]
    assert user == CAREGIVER and key == "intake/555" and "Mock" in str(result)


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
