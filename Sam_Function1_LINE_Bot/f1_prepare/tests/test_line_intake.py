from contextlib import closing
from datetime import datetime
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

    intake.command("/label")
    label = {"id": "100", "contentProvider": {"type": "line"}}
    old_button = approval_button(intake.image(label))
    assert intake.image(label) is None
    assert not intake.draft().approved
    assert bot.schedule.schedule_id == original.schedule_id
    active_picker = intake.command("/photos")["quickReply"]["items"][0]["action"]["text"]
    draft_picker = intake.command("/photos-draft")["quickReply"]["items"][0]["action"]["text"]
    assert active_picker == "/pill-active d1"
    assert draft_picker == "/pill-draft d1"
    intake.command("/pill d1")
    assert intake.image({"id": "101", "contentProvider": {"type": "line"}})["type"] == "flex"

    new_button = approval_button(intake.command("/edit d1 | Mock corrected | 2 | morning | after"))
    assert "已更新" in intake.approve(old_button)
    assert "已核准" in intake.approve(new_button)
    assert intake.draft() is None
    restored = Bot(*args)
    CaregiverIntake(restored)
    assert restored.schedule.schedule_id == bot.schedule.schedule_id
    assert restored.schedule.drugs[0].pills_per_dose == 2
    with closing(restored.connect()) as db:
        assert db.execute("SELECT image FROM line_pill_photos").fetchone()[0].startswith(b"\xff\xd8")
    monkeypatch.setattr("line_bot.httpx.get", lambda *a, **kw: httpx.Response(
        200, json={"endpoint": "https://example.com/line/webhook"},
        request=httpx.Request("GET", "https://api.line.me")
    ))
    monkeypatch.setattr(restored, "push", Mock())
    now = datetime.now(TAIPEI)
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
