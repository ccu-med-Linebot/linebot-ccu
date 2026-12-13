from contextlib import closing
from datetime import datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

import httpx
from PIL import Image

from contract.schema import Schedule
from f1_prepare.vlm import RawDrug
from line_bot import Bot, TAIPEI
from line_intake import CaregiverIntake


def test_caregiver_approval_changes_the_line_reminder(tmp_path, monkeypatch):
    fixture = Path(__file__).resolve().parents[2] / "contract/fixtures/schedule_example.json"
    original = Schedule.model_validate_json(fixture.read_bytes())
    patient, caregiver = "U" + "1" * 32, "U" + "2" * 32
    args = (original, patient, caregiver, "secret", "token", tmp_path / "line.db", {}, 1)
    bot = Bot(*args)
    intake = CaregiverIntake(bot)
    monkeypatch.setattr("line_intake.vlm.mode", lambda: "gemini")
    image = BytesIO()
    Image.new("RGB", (16, 16), "#E9C98F").save(image, "PNG")
    monkeypatch.setattr(intake, "download", lambda _: image.getvalue())
    monkeypatch.setattr("line_intake.vlm.extract_drugs", lambda _: [
        RawDrug(name="Mock", pills_per_dose=1, slots=["morning"], meal="after", color=None, shape=None)
    ])

    def approval_button(card):
        return card["contents"]["footer"]["contents"][0]["action"]["data"]

    monkeypatch.setattr("line_bot.httpx.get", lambda *a, **kw: httpx.Response(
        200, json={"endpoint": "https://example.com/line/webhook"},
        request=httpx.Request("GET", "https://api.line.me")
    ))
    intake.command("/label")
    label = {"id": "100", "contentProvider": {"type": "line"}}
    assert "Mock" in intake.image(label)["contents"]["body"]["contents"][0]["text"]
    assert intake.read("mode").startswith("pill:")
    assert "缺少照片" in str(intake.command("/review"))
    assert intake.image(label) is None
    assert not intake.draft().approved
    assert bot.schedule.schedule_id == original.schedule_id
    active_picker = intake.command("/photos")["quickReply"]["items"][0]["action"]["text"]
    draft_picker = intake.command("/photos-draft")["quickReply"]["items"][0]["action"]["text"]
    assert active_picker == "/pill-active d1"
    assert draft_picker == "/pill-draft d1"
    intake.command("/pill d1")
    review = intake.image({"id": "101", "contentProvider": {"type": "line"}})
    assert sum(c["type"] == "image" for c in review["contents"]["body"]["contents"]) == 2
    old_button = approval_button(review)

    new_button = approval_button(intake.command("/edit d1 | Mock corrected | 2 | morning | after"))
    assert "已更新" in intake.approve(old_button)
    confirmation = intake.handle({"type":"postback", "postback":{"data":new_button}})
    assert confirmation["contents"]["footer"]["contents"][0]["action"]["text"] == "/week"
    assert intake.draft() is None
    restored = Bot(*args)
    CaregiverIntake(restored)
    assert restored.schedule.schedule_id == bot.schedule.schedule_id
    assert restored.schedule.drugs[0].pills_per_dose == 2
    with closing(restored.connect()) as db:
        assert db.execute("SELECT image FROM line_pill_photos").fetchone()[0].startswith(b"\xff\xd8")
    monkeypatch.setattr(restored, "push", Mock())
    now = datetime.now(TAIPEI)
    # Approved data survives restart and reaches the paired patient without a dose event.
    restored.push.side_effect = httpx.ConnectError("offline")
    restored.tick(now)
    with closing(restored.connect()) as db:
        assert db.execute("SELECT count(*) FROM patient_update").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM doses").fetchone()[0] == 0
    restored.push.side_effect = None
    now += timedelta(minutes=2)
    restored.tick(now)
    recipient, update, retry_key = restored.push.call_args.args
    assert recipient == patient and "medicines/" in retry_key
    assert update["altText"] == "目前藥單"
    assert "Mock corrected" in str(update) and "image" in str(update)
    assert "confirm=" not in str(update)
    restored.push.reset_mock()
    restored.tick(now)
    restored.push.assert_not_called()
    restored.queue_test(patient, "reminder-event", now)
    restored.tick(now)
    reminder = restored.push.call_args.args[1]
    assert "Mock corrected" in reminder["contents"]["body"]["contents"][0]["text"]
    photo = reminder["contents"]["body"]["contents"][1]
    assert photo["type"] == "image"
    params = parse_qs(urlsplit(photo["url"]).query)
    expires, signature = int(params["expires"][0]), params["signature"][0]
    schedule_id = restored.schedule.schedule_id
    assert restored.read_photo(schedule_id, "d1", expires, signature).startswith(b"\xff\xd8")
    assert restored.read_photo(schedule_id, "d1", expires, "0" * 64) is None
    assert restored.read_photo(schedule_id, "d1", expires - 86400, signature) is None
    assert reminder["contents"]["footer"]["contents"][0]["action"]["data"].startswith("confirm=")
    assert CaregiverIntake(restored).command("/en")["altText"] == "Caregiver menu"
    assert restored.reminder("morning", "event")["altText"] == reminder["altText"]
    restored.set_language(patient, "en")
    reloaded = Bot(*args)
    CaregiverIntake(reloaded)
    assert reloaded.patient_menu()["altText"] == "Medication reminders"
    assert reloaded.reminder("morning", "event")["contents"]["footer"]["contents"][0]["action"]["label"] == "Taken"


def test_week_shows_seven_days_and_only_configured_clocks(tmp_path):
    fixture = Path(__file__).resolve().parents[2] / "contract/fixtures/schedule_example.json"
    schedule = Schedule.model_validate_json(fixture.read_bytes())
    slot = schedule.drugs[0].slots[0]
    bot = Bot(schedule, "U" + "1"*32, "U" + "2"*32, "secret", "token", tmp_path/"week.db",
              {slot: time(9, 15)}, 5)
    intake = CaregiverIntake(bot)
    intake.command("/en")
    body = intake.command("/week")["contents"]["body"]["contents"]
    for day, row in zip(("Mon","Tue","Wed","Thu","Fri","Sat","Sun"), body[2:9], strict=True):
        assert row["text"].startswith(day) and "09:15" in row["text"]
    assert any(schedule.drugs[0].name in row["text"] for row in body[9:])
    bot.schedule = None
    assert intake.command("/week")["contents"]["footer"]["contents"][0]["action"]["text"] == "/upload"

def test_adding_and_removing_preserves_existing_items_and_photos(tmp_path, monkeypatch):
    fixture = Path(__file__).resolve().parents[2] / "contract/fixtures/schedule_example.json"
    original = Schedule.model_validate_json(fixture.read_bytes())
    original.drugs = original.drugs[:1]
    bot = Bot(original, "U" + "1"*32, "U" + "2"*32, "secret", "token", tmp_path/"list.db", {}, 5)
    intake = CaregiverIntake(bot)
    intake.command("/en")
    monkeypatch.setattr("line_intake.vlm.mode", lambda: "gemini")
    monkeypatch.setattr(bot, "photo_urls",
                        lambda sid, ids: {i: "https://example.com/photo" for i in ids})
    image = BytesIO()
    Image.new("RGB", (16,16), "white").save(image, "PNG")
    monkeypatch.setattr(intake, "download", lambda _: image.getvalue())
    monkeypatch.setattr("line_intake.vlm.extract_drugs", lambda _: [
        RawDrug(name="Added", pills_per_dose=1, slots=["morning"], meal="after", color=None, shape=None)
    ])
    original_id = original.drugs[0].drug_id
    with closing(bot.connect()) as db, db:
        db.execute("INSERT INTO line_pill_photos VALUES (?, ?, ?)", (original.schedule_id, original_id, b"original"))
    assert "Add medicine" in str(intake.command("/upload"))
    def send(num):
        return intake.image({"id": str(num), "contentProvider": {"type": "line"}})
    intake.command("/add-label")
    send(201)
    send(202)
    intake.command("/add-label")
    send(203)
    send(204)
    draft = intake.draft()
    assert len(draft.drugs) == 3 and draft.drugs[0].drug_id == original_id
    assert len(bot.schedule.drugs) == 1
    ids = {d.drug_id for d in draft.drugs}
    assert ids <= intake.saved_photos(draft)
    intake.command("/add-label")
    assert intake.read("mode") is None
    removed = draft.drugs[1].drug_id
    intake.command(f"/remove {removed}")
    assert removed not in intake.saved_photos(draft)
    assert len(intake.draft().drugs) == 2
    intake.command("/add-label")
    send(205)
    send(206)
    latest = intake.draft()
    assert len(latest.drugs) == 3
    assert removed not in {d.drug_id for d in latest.drugs}
    assert "Approved" in intake.approve(f"approve={latest.schedule_id}:{latest.version}")
    assert len(bot.schedule.drugs) == 3


def test_saved_clock_sends_regular_reminder_at_new_time(tmp_path):
    fixture = Path(__file__).resolve().parents[2] / "contract/fixtures/schedule_example.json"
    original = Schedule.model_validate_json(fixture.read_bytes())
    original.drugs = original.drugs[:1]
    original.drugs[0].slots = ["morning"]
    args = (original, "U" + "1"*32, "U" + "2"*32, "secret", "token", tmp_path/"clock.db", {}, 5)
    intake = CaregiverIntake(Bot(*args))
    intake.command("/en")
    intake.command("/clock morning")
    assert "23:59" in str(intake.command("25:99"))
    configured = intake.command("08:30")
    assert "08:30" in str(configured)
    assert "no automatic reminders" in str(configured)
    buttons = configured["contents"]["footer"]["contents"]
    assert buttons[0]["action"]["text"] == "/clock-enable"
    assert {button["color"] for button in buttons} == {"#177668"}
    assert {button["style"] for button in buttons} == {"primary"}
    two_buttons = intake.command("/language")["contents"]["footer"]["contents"]
    assert [button["style"] for button in two_buttons] == ["primary", "secondary"]
    assert not intake.bot.times
    intake.command("/clock-enable")
    reloaded = Bot(*args)
    intake = CaregiverIntake(reloaded)
    reloaded.push = Mock()
    due = datetime.now(TAIPEI).replace(hour=8, minute=30, second=0, microsecond=0)
    reloaded.tick(due - timedelta(seconds=5))
    reloaded.push.assert_not_called()
    # A confirmed row created before the upgrade still suppresses a duplicate at 08:30.
    legacy_id = reloaded.legacy_scheduled_id(due, "morning")
    with closing(reloaded.connect()) as db, db:
        db.execute("INSERT INTO doses (id,slot,due,reminded,confirmed) VALUES (?,?,?,1,1)",
                   (legacy_id, "morning", due.isoformat()))
    reloaded.tick(due)
    reloaded.push.assert_not_called()

    intake.command("/clock morning")
    assert "will remind at 09:15" in str(intake.command("09:15"))

    reloaded = Bot(*args)
    intake = CaregiverIntake(reloaded)
    reloaded.push = Mock()
    next_due = due.replace(hour=9, minute=15)
    reloaded.tick(next_due - timedelta(seconds=1))
    reloaded.push.assert_not_called()
    reloaded.tick(next_due)
    reloaded.tick(next_due + timedelta(seconds=1))
    reloaded.push.assert_called_once()
    patient, reminder, retry_key = reloaded.push.call_args.args
    assert patient == reloaded.patient and retry_key.endswith("/reminder")
    assert "測試" not in reminder["altText"] and "08:30" in str(reminder)
    action = reminder["contents"]["footer"]["contents"][0]["action"]
    assert action["label"] == "已服藥" and action["data"] != f"confirm={legacy_id}"
    assert reloaded.confirm(reloaded.patient, action["data"])
    with closing(reloaded.connect()) as db:
        assert db.execute("SELECT count(*), sum(confirmed) FROM doses").fetchone() == (2, 2)

    intake.command("/clock morning")
    intake.command("10:00")
    reloaded.tick(due.replace(hour=10, minute=0))
    assert reloaded.push.call_count == 3
    recipient, notification, key = reloaded.push.call_args_list[1].args
    assert recipient == reloaded.caregiver and key.endswith("/caregiver-confirmation")
    assert notification["altText"] == "Dose confirmed"
    assert reloaded.push.call_args.args[2].endswith("/reminder")
    assert "09:15" in str(reloaded.push.call_args.args[1])


def test_taken_notifies_the_caregiver_once_even_after_restart(tmp_path):
    fixture = Path(__file__).resolve().parents[2] / "contract/fixtures/schedule_example.json"
    schedule = Schedule.model_validate_json(fixture.read_bytes())
    slot = schedule.drugs[0].slots[0]
    patient, caregiver = "U" + "1" * 32, "U" + "2" * 32
    args = (schedule, patient, caregiver, "secret", "token", tmp_path / "line.db", {slot: time(9, 15)}, 5)
    bot = Bot(*args)
    bot.set_language(caregiver, "en")
    bot.push = Mock()
    due = datetime.now(TAIPEI).replace(hour=9, minute=15, second=0, microsecond=0)
    bot.tick(due)
    reminder = bot.push.call_args.args[1]
    data = reminder["contents"]["footer"]["contents"][0]["action"]["data"]
    assert not bot.confirm(caregiver, data)
    assert bot.confirm(patient, data)
    assert not bot.confirm(patient, data)

    bot.push.reset_mock(side_effect=True)
    bot.push.side_effect = httpx.ConnectError("offline")
    bot.tick(due + timedelta(seconds=5))
    recipient, message, retry_key = bot.push.call_args.args
    assert recipient == caregiver
    assert message["altText"] == "Dose confirmed"
    assert f"{slot.title()} dose" in str(message) and "09:15" in str(message)

    restored = Bot(*args)
    restored.push = Mock()
    restored.tick(due + timedelta(minutes=6))
    restored.tick(due + timedelta(minutes=7))
    restored.push.assert_called_once_with(caregiver, message, retry_key)
