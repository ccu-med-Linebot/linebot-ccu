import base64
import hashlib
import hmac
import json
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

import line_bot
from contract.schema import Schedule
from line_families import Families


def test_invites_expire_and_are_single_use(tmp_path):
    families = Families(tmp_path)
    first = families.register("caregiver")
    second = families.register("other")
    old = families.invite("caregiver")
    code = families.invite("caregiver")
    assert not families.join("patient", old)
    assert not families.join("other", code)
    assert families.join("patient", code) == first
    assert not families.join("third", code)
    assert not families.invite("caregiver")
    code = families.invite("other")
    with closing(families.connect()) as db, db:
        db.execute("UPDATE families SET expires=0 WHERE id=?", (second,))
    assert not families.join("third", code)
    assert Families(tmp_path).members(first) == {"patient": "patient", "caregiver": "caregiver"}


def test_legacy_import_preserves_existing_chat_membership(tmp_path):
    families = Families(tmp_path)
    current = families.register("current")
    families.join("patient", families.invite("current"))
    assert families.register("legacy", "patient", "old") is None
    assert families.register("patient", "other", "old") is None
    assert families.members(current) == {"caregiver": "current", "patient": "patient"}
    assert families.membership("legacy") is None
    assert families.register("legacy", "other", "old") == "old"
    assert families.register("legacy", "other", "old") == "old"
    assert families.register("legacy", "different", "old") is None


def test_new_family_webhook_and_guided_corrections(tmp_path, monkeypatch):
    caregiver, patient, other = ("U" + c * 32 for c in "123")
    for key, value in {
        "LOCAL_DB": str(tmp_path), "LINE_CHANNEL_SECRET": "test", "LINE_CHANNEL_ACCESS_TOKEN": "test",
        "LINE_PATIENT_USER_ID": patient, "LINE_CAREGIVER_USER_ID": caregiver,
        "LINE_SCHEDULE_FILE": str(tmp_path/"missing-legacy.json"),
        "LINE_IMPORT_LEGACY": "", "LINE_TEST_ONLY": "1",
    }.items():
        monkeypatch.setenv(key, value)
    replies = []
    async def collect(state, event, result):
        replies.append(result)
    monkeypatch.setattr(line_bot, "reply", collect)
    monkeypatch.setattr(line_bot, "link_menu", lambda *_: None)
    async def unlink(*_):
        pass
    monkeypatch.setattr(line_bot, "unlink_menu", unlink)

    def send(user, text=None, data=None):
        event = {"source": {"userId": user, "type": "user"}, "type": "follow"}
        if text is not None:
            event.update(type="message", message={"type": "text", "text": text})
        if data:
            event.update(type="postback", postback={"data": data})
        body = json.dumps({"events": [event]}).encode()
        sig = base64.b64encode(hmac.digest(b"test", body, hashlib.sha256)).decode()
        result = client.post("/line/webhook", headers={"x-line-signature": sig}, content=body)
        assert result.status_code == 200
        return replies[-1]

    def action(card, index=0):
        return card["contents"]["footer"]["contents"][index]["action"]

    with TestClient(line_bot.app) as client:
        assert action(send(caregiver))["text"] == "/caregiver"
        send(caregiver, "/caregiver")
        send(other, "/caregiver")
        assert action(send(caregiver, "/family"))["text"] == "/invite"
        code = action(send(caregiver, "/invite"))["clipboardText"]
        send(patient, code)
        send(caregiver, "/en")
        family, _ = line_bot.app.state.families.membership(caregiver)
        current = line_bot.app.state.sessions[family]
        assert current.bot.patient == patient
        assert current.bot.schedule is None
        schedule = Schedule.model_validate_json((Path(line_bot.__file__).parent /
                    "contract/fixtures/schedule_example.json").read_bytes())
        monkeypatch.setattr(line_bot.Bot, "photo_urls", lambda bot, sid, ids:
                            {key: "https://example.com/photo" for key in ids})
        with closing(current.bot.connect()) as db, db:
            db.executemany("INSERT INTO line_pill_photos VALUES(?,?,?)",
                           [(schedule.schedule_id, d.drug_id, b"test") for d in schedule.drugs])
            current.intake.save(db, "draft", schedule.model_dump_json())
        fields = send(caregiver, data=action(send(caregiver, "/correct"))["data"])
        send(caregiver, data=action(fields, 1)["data"])
        send(caregiver, "abc")
        reviewed = send(caregiver, "4")
        approve = action(reviewed)["data"]
        assert current.intake.draft().drugs[0].pills_per_dose == 4
        send(caregiver, data=approve)
        assert current.bot.schedule.drugs[0].pills_per_dose == 4
        fields = send(caregiver, data=action(send(caregiver, "/correct"))["data"])
        meals = send(caregiver, data=action(fields, 3)["data"])
        reviewed = send(caregiver, data=action(meals, 0)["data"])
        assert current.intake.draft().drugs[0].meal == "before"
        assert current.bot.schedule.schedule_id != current.intake.draft().schedule_id
        send(caregiver, data=approve)
        assert current.intake.draft()
        send(caregiver, data=action(reviewed)["data"])
        fields = send(caregiver, data=action(send(caregiver, "/correct"))["data"])
        times = send(caregiver, data=action(fields, 2)["data"])
        times = send(caregiver, data=action(times, 3)["data"])
        save = next(b["action"]["data"] for b in times["contents"]["footer"]["contents"]
                    if b["action"]["label"] == "Save times")
        reviewed = send(caregiver, data=save)
        assert action(reviewed)["data"].startswith("approve=")
        fields = send(caregiver, data=action(send(caregiver, "/correct"))["data"])
        send(caregiver, data=action(fields)["data"])
        reviewed = send(caregiver, "Updated example")
        assert current.intake.draft().drugs[0].name == "Updated example"
        assert action(reviewed)["text"] == "/upload"
        assert "Preview only" in str(send(caregiver, "/week"))
        other_family, _ = line_bot.app.state.families.membership(other)
        assert line_bot.app.state.sessions[other_family].bot.schedule is None
        assert line_bot.app.state.sessions[other_family].intake.draft() is None
    with TestClient(line_bot.app) as client:
        restored = line_bot.app.state.sessions[family].bot
        assert restored.schedule.drugs[0].meal == "before"
        assert restored.patient == patient



    with TestClient(line_bot.app) as client:
        assert action(send(patient, "/family"))["text"] == "/change-role"
        leave = action(send(patient, "/change-role"))["data"]
        assert action(send(patient, data=leave))["text"] == "/caregiver"
        assert current.families.membership(patient) is None
        send(patient, "/caregiver")
        patient_home, _ = current.families.membership(patient)
        assert patient_home != family
        assert action(send(patient, "/family"))["text"] == "/invite"
        leave = action(send(patient, "/change-role"))["data"]
        send(patient, data=leave)
        code = action(send(other, "/invite"))["clipboardText"]
        send(patient, "/patient")
        send(patient, code)
        assert current.families.membership(patient) == (other_family, "patient")
        assert "等待照顧者核准藥單" in str(send(patient, "/meds"))
        assert line_bot.app.state.sessions[family].bot.patient is None
        assert line_bot.app.state.sessions[family].bot.sharing_paused
        assert line_bot.app.state.sessions[family].bot.schedule is not None
        leave = action(send(other, "/change-role"))["data"]
        send(other, data=leave)
        assert current.families.membership(patient) is None
        send(patient, "/caregiver")
        assert current.families.membership(patient) == (patient_home, "caregiver")


    with TestClient(line_bot.app) as client:
        former = line_bot.app.state.sessions[family].bot
        assert former.sharing_paused
        code = action(send(caregiver, "/invite"))["clipboardText"]
        send(other, code)
        assert current.families.membership(other) == (family, "patient")
        assert "等待照顧者核准藥單" in str(send(other, "/meds"))
        assert action(send(caregiver, data=leave))["text"] == "/change-role"
        assert current.families.membership(other) == (family, "patient")
