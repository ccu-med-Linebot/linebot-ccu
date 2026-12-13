import base64
import hashlib
import hmac
import json

from fastapi.testclient import TestClient

import line_bot
from conftest import CAREGIVER, OTHER, PATIENT, fixture_schedule, png, postgres_store, use_postgres


def action(card, index=0):
    return card["contents"]["footer"]["contents"][index]["action"]


def test_pairing_corrections_and_leaving_through_the_webhook(tmp_path, monkeypatch):
    for key, value in {
        "LOCAL_DB": str(tmp_path), "LINE_CHANNEL_SECRET": "test", "LINE_CHANNEL_ACCESS_TOKEN": "test",
        "LINE_TEST_ONLY": "1", "PUBLIC_BASE_URL": "https://bot.example", "SCHEDULER": "cloud", "STORE": "",
        "TICK_TOKEN": "tick-secret",
    }.items():
        monkeypatch.setenv(key, value)
    replies = []

    async def collect(state, event, result):
        replies.append(result)

    async def unlink(*_):
        pass

    if use_postgres():
        shared = postgres_store()  # one store for every restart below, like a real database
        monkeypatch.setattr(line_bot, "make_store", lambda: shared)
    monkeypatch.setattr(line_bot, "reply", collect)
    pushed = []
    monkeypatch.setattr(line_bot.Bot, "push", lambda bot, user, message, key: pushed.append((user, key)))
    monkeypatch.setattr(line_bot, "link_menu", lambda *_: None)
    monkeypatch.setattr(line_bot, "unlink_menu", unlink)

    def send(user, text=None, data=None):
        event = {"source": {"userId": user, "type": "user"}, "type": "follow", "replyToken": "r"}
        if text is not None:
            event.update(type="message", message={"type": "text", "text": text})
        if data:
            event.update(type="postback", postback={"data": data})
        body = json.dumps({"events": [event]}).encode()
        sig = base64.b64encode(hmac.digest(b"test", body, hashlib.sha256)).decode()
        result = client.post("/line/webhook", headers={"x-line-signature": sig}, content=body)
        assert result.status_code == 200
        return replies[-1]

    with TestClient(line_bot.app) as client:
        store = line_bot.app.state.store
        assert client.get("/healthz").json() == {"ok": True}
        assert client.post("/tasks/tick").status_code == 403
        assert client.post("/tasks/tick", headers={"x-tick-token": "wrong"}).status_code == 403
        assert action(send(CAREGIVER))["text"] == "/caregiver"
        send(CAREGIVER, "/caregiver")
        send(OTHER, "/caregiver")
        assert action(send(CAREGIVER, "/family"))["text"] == "/invite"
        code = action(send(CAREGIVER, "/invite"))["clipboardText"]
        assert "Invalid code" in send(PATIENT, "0123456789")["text"]
        send(PATIENT, code)
        send(CAREGIVER, "/en")
        family, _ = store.membership(CAREGIVER)
        current = line_bot.app.state.sessions[family]
        assert current.bot.patient == PATIENT and current.bot.schedule is None
        assert client.post("/tasks/tick", headers={"x-tick-token": "tick-secret"}).json() == {"families": 2}

        schedule = fixture_schedule()
        for drug in schedule.drugs:
            store.put_photo(family, schedule.schedule_id, drug.drug_id, png())
        current.intake.save_draft(schedule, confirmed=set())

        # Correct the dose of row 1 with the guided editor, then confirm every row.
        fields = send(CAREGIVER, data=action(send(CAREGIVER, "/correct"))["data"])
        send(CAREGIVER, data=action(fields, 1)["data"])
        send(CAREGIVER, "abc")  # not a number: asks again
        row = send(CAREGIVER, "4")
        assert current.intake.draft().drugs[0].pills_per_dose == 4
        assert row["altText"] == "2 · Row 1 of 3"
        for _ in schedule.drugs:
            row = send(CAREGIVER, data=action(row)["data"])
        approve = action(row)["data"]
        assert approve.startswith("approve=")
        send(CAREGIVER, data=approve)
        assert current.bot.schedule.drugs[0].pills_per_dose == 4
        assert set(store.photos(family, current.bot.schedule.schedule_id)) == {d.drug_id for d in schedule.drugs}

        # Editing the approved list starts a draft whose rows are already checked.
        fields = send(CAREGIVER, data=action(send(CAREGIVER, "/correct"))["data"])
        meals = send(CAREGIVER, data=action(fields, 3)["data"])
        row = send(CAREGIVER, data=action(meals, 0)["data"])
        assert current.intake.draft().drugs[0].meal == "before"
        assert current.bot.schedule.schedule_id != current.intake.draft().schedule_id
        send(CAREGIVER, data=approve)  # the old approval button no longer applies
        assert current.intake.draft()
        summary = send(CAREGIVER, data=action(row)["data"])
        assert action(summary)["data"].startswith("approve=")

        fields = send(CAREGIVER, data=action(send(CAREGIVER, "/correct"))["data"])
        times = send(CAREGIVER, data=action(fields, 2)["data"])
        times = send(CAREGIVER, data=action(times, 3)["data"])
        save = next(b["action"]["data"] for b in times["contents"]["footer"]["contents"]
                    if b["action"]["label"] == "Save times")
        row = send(CAREGIVER, data=save)
        assert action(row)["data"].startswith("row=confirm:")
        fields = send(CAREGIVER, data=action(send(CAREGIVER, "/correct"))["data"])
        send(CAREGIVER, data=action(fields)["data"])
        send(CAREGIVER, "Updated example")
        assert current.intake.draft().drugs[0].name == "Updated example"
        assert "Preview only" in str(send(CAREGIVER, "/week"))
        other_family, _ = store.membership(OTHER)
        assert line_bot.app.state.sessions[other_family].bot.schedule is None
        assert line_bot.app.state.sessions[other_family].intake.draft() is None

    with TestClient(line_bot.app) as client:
        restored = line_bot.app.state.sessions.get(family) or line_bot.session(line_bot.app.state, family)
        assert restored.bot.schedule.drugs[0].meal == "after"  # the draft change was never approved
        assert restored.intake.draft().drugs[0].meal == "before"
        assert restored.bot.patient == PATIENT

    with TestClient(line_bot.app) as client:
        store = line_bot.app.state.store
        assert action(send(PATIENT, "/family"))["text"] == "/change-role"
        leave = action(send(PATIENT, "/change-role"))["data"]
        assert action(send(PATIENT, data=leave))["text"] == "/caregiver"
        assert store.membership(PATIENT) is None
        send(PATIENT, "/caregiver")
        patient_home, _ = store.membership(PATIENT)
        assert patient_home != family
        assert action(send(PATIENT, "/family"))["text"] == "/invite"
        leave = action(send(PATIENT, "/change-role"))["data"]
        send(PATIENT, data=leave)
        code = action(send(OTHER, "/invite"))["clipboardText"]
        send(PATIENT, "/patient")
        send(PATIENT, code)
        assert store.membership(PATIENT) == (other_family, "patient")
        assert "等待照顧者核准藥單" in str(send(PATIENT, "/meds"))
        assert line_bot.session(line_bot.app.state, family).bot.patient is None
        assert line_bot.session(line_bot.app.state, family).bot.sharing_paused
        assert line_bot.session(line_bot.app.state, family).bot.schedule is not None
        leave = action(send(OTHER, "/change-role"))["data"]
        send(OTHER, data=leave)
        assert store.membership(PATIENT) is None
        send(PATIENT, "/caregiver")
        assert store.membership(PATIENT) == (patient_home, "caregiver")

    with TestClient(line_bot.app) as client:
        store = line_bot.app.state.store
        former = line_bot.session(line_bot.app.state, family).bot
        assert former.sharing_paused
        code = action(send(CAREGIVER, "/invite"))["clipboardText"]
        send(OTHER, code)
        assert store.membership(OTHER) == (family, "patient")
        assert "等待照顧者核准藥單" in str(send(OTHER, "/meds"))
        assert action(send(CAREGIVER, data=leave))["text"] == "/change-role"  # a stale leave button does nothing
        assert store.membership(OTHER) == (family, "patient")
