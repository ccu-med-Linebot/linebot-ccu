from datetime import datetime, time, timedelta
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

import httpx

from conftest import CAREGIVER, PATIENT, Clock, fixture_schedule, make_bot, make_family, png
from f1_prepare.vlm import RawDrug
from line_bot import TAIPEI
from line_intake import CaregiverIntake


def footer(card, index=0):
    return card["contents"]["footer"]["contents"][index]["action"]


def footer_actions(card):
    return [button["action"] for button in card["contents"]["footer"]["contents"]]


def setup_reader(monkeypatch, intake, drugs):
    monkeypatch.setattr("line_intake.vlm.mode", lambda: "gemini")
    monkeypatch.setattr(intake, "download", lambda _: png("#E9C98F"))
    monkeypatch.setattr("line_intake.vlm.extract_drugs", lambda _: drugs)


def label(message_id):
    return {"id": str(message_id), "contentProvider": {"type": "line"}}


def test_caregiver_approval_changes_the_line_reminder(store, monkeypatch):
    original = fixture_schedule()
    family = make_family(store, original)
    bot = make_bot(store, family)
    intake = CaregiverIntake(bot)
    setup_reader(monkeypatch, intake, [
        RawDrug(name="Mock", pills_per_dose=1, slots=["morning"], meal="after", color=None, shape=None)])

    intake.command("/label")
    row = intake.image(label(100))
    assert "Mock" in str(row)
    assert footer(row)["text"] == "/pill-draft d1"  # no TFDA match, so a photo is needed first
    assert intake.image(label(100)) is None  # LINE redelivery is ignored
    assert not intake.draft().approved
    assert bot.schedule.schedule_id == original.schedule_id
    assert intake.command("/photos")["quickReply"]["items"][0]["action"]["text"] == "/pill-active d1"
    assert intake.command("/photos-draft")["quickReply"]["items"][0]["action"]["text"] == "/pill-draft d1"

    intake.command("/pill-draft d1")
    row = intake.image(label(101))
    assert "Photo saved" in str(row) or "已儲存照片" in str(row)
    assert sum(c["type"] == "image" for c in row["contents"]["body"]["contents"]) == 2  # label + pill
    confirm = footer(row)["data"]
    assert confirm.startswith("row=confirm:")
    summary = intake.handle({"type": "postback", "postback": {"data": confirm}})
    old_approve = footer(summary)["data"]
    assert old_approve.startswith("approve=")

    edited = intake.command("/edit d1 | Mock corrected | 2 | morning | after")
    assert intake.confirmed_rows() == set()
    assert "已更新" in intake.approve(old_approve)
    stale = intake.handle({"type": "postback", "postback": {"data": confirm}})
    assert "draft changed" in str(stale) or "草稿已更新" in str(stale)
    summary = intake.handle({"type": "postback", "postback": {"data": footer(edited)["data"]}})
    confirmation = intake.handle({"type": "postback", "postback": {"data": footer(summary)["data"]}})
    assert footer(confirmation)["text"] == "/week"
    assert intake.draft() is None

    restored = make_bot(store, family)
    assert restored.schedule.schedule_id == bot.schedule.schedule_id
    assert restored.schedule.drugs[0].pills_per_dose == 2
    assert set(store.photos(family, restored.schedule.schedule_id)) == {"d1"}  # label photos are dropped
    assert store.get_photo(family, restored.schedule.schedule_id, "d1").startswith(b"\xff\xd8")

    restored.push = Mock(side_effect=httpx.ConnectError("offline"))
    now = datetime.now(TAIPEI)
    restored.tick(now)  # the approved list survives a failed delivery
    assert store.get(family, "patient_update") and store.doses(family) == []
    restored.push.side_effect = None
    restored.tick(now + timedelta(minutes=2))
    recipient, update, retry_key = restored.push.call_args.args
    assert recipient == PATIENT and "medicines/" in retry_key
    assert update["altText"] == "目前藥單" and "Mock corrected" in str(update) and "confirm=" not in str(update)
    restored.push.reset_mock()
    restored.tick(now + timedelta(minutes=2))
    restored.push.assert_not_called()

    restored.queue_test(PATIENT, "reminder-event", now)
    restored.tick(now)
    reminder = restored.push.call_args.args[1]
    assert "Mock corrected" in reminder["contents"]["body"]["contents"][0]["text"]
    photo = reminder["contents"]["body"]["contents"][1]
    params = parse_qs(urlsplit(photo["url"]).query)
    expires, signature = int(params["expires"][0]), params["signature"][0]
    schedule_id = restored.schedule.schedule_id
    assert photo["url"].startswith(f"https://bot.example/line/photos/{family}/")
    assert restored.read_photo(schedule_id, "d1", expires, signature).startswith(b"\xff\xd8")
    assert restored.read_photo(schedule_id, "d1", expires, "0" * 64) is None
    assert restored.read_photo(schedule_id, "d1", expires - 86400, signature) is None
    data = footer(reminder)["data"]
    assert data.startswith("confirm=")
    assert "已記錄" in restored.confirm(PATIENT, data)["text"]
    assert "已記錄過" in restored.confirm(PATIENT, data)["text"]
    assert restored.confirm(CAREGIVER, data) is None

    assert CaregiverIntake(restored).command("/en")["altText"] == "Caregiver menu"
    restored.set_language(PATIENT, "en")
    reloaded = make_bot(store, family)
    assert reloaded.patient_menu()["altText"] == "Medication reminders"
    assert footer(reloaded.reminder("morning", "event"))["label"] == "Taken"


def test_week_shows_seven_days_and_only_configured_clocks(store):
    schedule = fixture_schedule()
    slot = schedule.drugs[0].slots[0]
    bot = make_bot(store, make_family(store, schedule), times={slot: time(9, 15)})
    intake = CaregiverIntake(bot)
    intake.command("/en")
    body = intake.command("/week")["contents"]["body"]["contents"]
    for day, row in zip(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), body[2:9], strict=True):
        assert row["text"].startswith(day) and "09:15" in row["text"]
    assert any(schedule.drugs[0].name in row["text"] for row in body[9:])
    bot.schedule = None
    assert footer(intake.command("/week"))["text"] == "/upload"


def test_adding_a_label_keeps_checked_rows_and_photos(store, monkeypatch):
    original = fixture_schedule(drugs=1)
    family = make_family(store, original)
    bot = make_bot(store, family)
    intake = CaregiverIntake(bot)
    intake.command("/en")
    original_id = original.drugs[0].drug_id
    store.put_photo(family, original.schedule_id, original_id, png("white"))
    setup_reader(monkeypatch, intake, [
        RawDrug(name="Added", pills_per_dose=1, slots=["morning"], meal="after", color=None, shape=None)])

    def add_one(message_id):
        intake.command("/add-label")
        row = intake.image(label(message_id))
        assert footer(row)["text"].startswith("/pill-draft ")
        intake.command(footer(row)["text"])
        row = intake.image(label(message_id + 1))
        return intake.handle({"type": "postback", "postback": {"data": footer(row)["data"]}})

    summary = add_one(201)
    draft = intake.draft()
    assert len(draft.drugs) == 2 and draft.drugs[0].drug_id == original_id
    assert intake.confirmed_rows() == {d.drug_id for d in draft.drugs}  # the approved row stays checked
    assert footer(summary)["data"].startswith("approve=")
    assert {d.drug_id for d in draft.drugs} <= set(intake.saved_photos(draft))
    assert len(bot.schedule.drugs) == 1

    for message_id in range(203, 219, 2):  # 8 more rows: 10 in total
        add_one(message_id)
    assert len(intake.draft().drugs) == 10
    assert "/add-label" not in str(intake.command("/summary"))
    assert intake.command("/add-label")["altText"].startswith("2 · Check")

    removed = intake.draft().drugs[1].drug_id
    intake.command(f"/remove {removed}")
    assert removed not in intake.saved_photos(intake.draft())
    latest = intake.draft()
    assert len(latest.drugs) == 9
    assert "Approved" in intake.approve(f"approve={latest.schedule_id}:{latest.version}")
    assert len(bot.schedule.drugs) == 9
    assert set(store.photos(family, latest.schedule_id)) == {d.drug_id for d in latest.drugs}


def test_saved_clock_sends_regular_reminder_at_new_time(store):
    original = fixture_schedule(drugs=1)
    original.drugs[0].slots = ["morning"]
    family = make_family(store, original)
    clock = Clock()
    intake = CaregiverIntake(make_bot(store, family, delay=5, now=clock))
    intake.command("/en")
    intake.command("/clock morning")
    assert "23:59" in str(intake.command("25:99"))
    configured = intake.command("08:30")
    assert "08:30" in str(configured) and "no automatic reminders" in str(configured)
    buttons = configured["contents"]["footer"]["contents"]
    assert buttons[0]["action"]["text"] == "/clock-enable"
    assert {button["color"] for button in buttons} == {"#177668"}
    assert {button["style"] for button in buttons} == {"primary"}
    two_buttons = intake.command("/language")["contents"]["footer"]["contents"]
    assert [button["style"] for button in two_buttons] == ["primary", "secondary"]
    assert not intake.bot.times
    intake.command("/clock-enable")

    bot = make_bot(store, family, delay=5, now=clock)
    intake = CaregiverIntake(bot)
    bot.push = Mock()

    def sent(kind):
        return [call.args for call in bot.push.call_args_list if f"/{kind}" in call.args[2]]

    due = clock.when.replace(hour=8, minute=30)
    bot.tick(due - timedelta(seconds=5))
    # Enabling the times told the patient; no reminder yet.
    assert len(sent("medicines/times/")) == 1 and "08:30" in str(sent("medicines/times/")[0][1])
    assert sent("reminder") == []
    bot.tick(due)
    bot.tick(due + timedelta(seconds=5))
    assert len(sent("reminder")) == 1
    first = footer(sent("reminder")[0][1])["data"]
    clock.when = due + timedelta(minutes=1)
    assert "已記錄 ✓" in bot.confirm(PATIENT, first)["text"]

    clock.when = due + timedelta(minutes=10)
    intake.command("/clock morning")
    assert "will remind at 09:15" in str(intake.command("09:15"))
    next_due = due.replace(hour=9, minute=15)
    bot.tick(next_due - timedelta(seconds=1))
    assert len(sent("reminder")) == 1 and len(sent("medicines/times/")) == 2  # the new time was shared
    assert "09:15" in str(sent("medicines/times/")[-1][1])
    bot.tick(next_due)
    bot.tick(next_due + timedelta(seconds=1))
    assert len(sent("reminder")) == 2
    patient, reminder, retry_key = sent("reminder")[-1]
    assert patient == PATIENT and retry_key.endswith("/reminder")
    assert "測試" not in reminder["altText"] and "08:30" in str(reminder)
    action = footer(reminder)
    assert action["label"] == "已服藥" and action["data"] != first
    assert bot.confirm(PATIENT, action["data"])
    assert [d["confirmed"] for d in store.doses(family)] == [True, True]

    clock.when = next_due + timedelta(minutes=10)
    intake.command("/clock morning")
    intake.command("10:00")
    bot.tick(due.replace(hour=10, minute=0))
    assert len(sent("reminder")) == 3
    assert "09:15" in str(sent("reminder")[-1][1])
