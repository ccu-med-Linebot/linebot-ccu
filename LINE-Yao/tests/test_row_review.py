from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from conftest import PATIENT, make_bot, make_family, png
from f1_prepare.images import thumbnail
from f1_prepare.vlm import RawDrug
from line_intake import CaregiverIntake

LABEL = [
    RawDrug(name="Amlodipine Sandoz 5mg", pills_per_dose=1, slots=["morning"], meal="after", color=None, shape=None),
    RawDrug(name="Omezol Cap. 20mg", pills_per_dose=1, slots=["morning", "evening"], meal="before", color=None, shape=None),
    RawDrug(name="保栓通膜衣錠75毫克", pills_per_dose=1, slots=["noon"], meal="after", color=None, shape=None),
    RawDrug(name="降壓寧錠 10mg", pills_per_dose=1, slots=["bedtime"], meal="none", color=None, shape=None),
    RawDrug(name="Glucomine F.C. 500mg", pills_per_dose=None, slots=["evening"], meal="after", color=None, shape=None),
]
PILL_COLORS = ["#C0392B", "#2980B9", "#27AE60", "#8E44AD", "#F39C12"]


def footer(card):
    return [button["action"] for button in card["contents"]["footer"]["contents"]]


def quick(card):
    return [item["action"] for item in card.get("quickReply", {}).get("items", [])]


def send_photo(intake, message_id):
    return intake.image({"id": str(message_id), "contentProvider": {"type": "line"}})


@pytest.fixture
def intake(store, monkeypatch):
    bot = make_bot(store, make_family(store))
    intake = CaregiverIntake(bot)
    intake.command("/en")
    photos = {"1": png("#E9C98F")} | {str(10 + i): png(color, (40, 30)) for i, color in enumerate(PILL_COLORS)}
    monkeypatch.setattr("line_intake.vlm.mode", lambda: "gemini")
    monkeypatch.setattr("line_intake.vlm.extract_drugs", lambda _: LABEL)
    monkeypatch.setattr(intake, "download", lambda message_id: photos[message_id])
    intake.photos = photos
    return intake


def test_five_medicine_label_is_checked_one_row_at_a_time_with_caregiver_photos(intake, store):
    intake.command("/label")
    row = send_photo(intake, 1)
    assert row["altText"] == "2 · Row 1 of 5"
    assert "Found 5 medicines. Take a photo of each pill" in str(row)
    assert "TFDA reference photo" not in str(row)
    assert store.photos(intake.family, intake.draft().schedule_id).keys() == {"_label"}  # no pill photos yet
    # The row is waiting for its photo: the next picture is taken as this pill, straight from the camera.
    assert intake.read("mode").endswith(":d1")
    assert [a["type"] for a in quick(row)[:2]] == ["camera", "cameraRoll"]
    assert "approve=" not in str(intake.command("/summary"))

    for index in range(4):
        row = intake.command(f"/row {index + 1}")  # opening a row card arms it for that pill's photo
        assert intake.read("mode").endswith(f":d{index + 1}")
        row = send_photo(intake, 10 + index)
        assert "Photo saved" in str(row)
        confirm = footer(row)[0]
        assert confirm["data"].startswith("row=confirm:") and confirm["data"].endswith(f":d{index + 1}")
        row = intake.handle({"type": "postback", "postback": {"data": confirm["data"]}})
    assert row["altText"] == "2 · Row 5 of 5"
    assert "Dose: missing" in str(row)
    send_photo(intake, 14)
    row = intake.command("/row 5")
    assert footer(row)[0]["data"].endswith(":d5:choose")  # incomplete: edit before it can be confirmed
    attempt = intake.approve(f"approve={intake.draft().schedule_id}:{intake.draft().version}")
    assert "Fill in" in attempt

    row = intake.command("/edit d5 | Glucomine F.C. 500mg | 1 | evening | after")
    summary = intake.handle({"type": "postback", "postback": {"data": footer(row)[0]["data"]}})
    approve = footer(summary)[0]["data"]
    assert approve.startswith("approve=")
    assert "Approved" in intake.approve(approve)

    # The elder sees exactly the caregiver's photos: in the reminder and in the medicine list.
    bot = intake.bot
    schedule = bot.schedule
    assert set(store.photos(intake.family, schedule.schedule_id)) == {f"d{i}" for i in range(1, 6)}
    assert {meta["source"] for meta in store.photos(intake.family, schedule.schedule_id).values()} == {"caregiver"}
    reminder = bot.reminder("evening", "dose-1")
    for card in (reminder["contents"]["contents"] if reminder["contents"]["type"] == "carousel" else [reminder["contents"]]):
        for item in card["body"]["contents"]:
            if item["type"] == "image":
                drug_id = urlsplit(item["url"]).path.rsplit("/", 1)[-1]
                query = parse_qs(urlsplit(item["url"]).query)
                served = bot.read_photo(schedule.schedule_id, drug_id, int(query["expires"][0]), query["signature"][0])
                index = int(drug_id[1:]) - 1
                assert served == thumbnail(thumbnail(intake.photos[str(10 + index)]))
    medicines = bot.current_medicines()
    assert sum(item["type"] == "image" for item in medicines["contents"]["body"]["contents"]) == 3  # first page
    assert bot.patient == PATIENT


def test_rename_rechecks_the_tfda_name_and_keeps_the_photo(intake, store):
    intake.command("/label")
    send_photo(intake, 1)
    send_photo(intake, 10)  # photo for row 1
    sid = intake.draft().schedule_id
    before = store.get_photo(intake.family, sid, "d1")
    intake.command("/edit d1 | 降壓寧錠 10mg | 1 | morning | after")
    assert not intake.draft().drugs[0].verified
    assert "Not matched in the TFDA list" in str(intake.command("/row 1"))
    intake.command("/edit d1 | Amlodipine Sandoz 5mg | 1 | morning | after")
    assert intake.draft().drugs[0].verified
    assert "TFDA match" in str(intake.command("/row 1"))
    assert store.get_photo(intake.family, sid, "d1") == before


def test_retake_replaces_the_photo_and_unchecks_the_row(intake, store):
    intake.command("/label")
    send_photo(intake, 1)
    row = send_photo(intake, 10)
    intake.handle({"type": "postback", "postback": {"data": footer(row)[0]["data"]}})
    assert "d1" in intake.confirmed_rows()
    row = intake.command("/row 1")
    retake = next(a for a in footer(row) if a.get("text") == "/pill-draft d1")
    intake.command(retake["text"])
    send_photo(intake, 11)
    assert "d1" not in intake.confirmed_rows()
    assert store.get_photo(intake.family, intake.draft().schedule_id, "d1") == thumbnail(intake.photos["11"])


def test_transparent_photos_get_a_white_background():
    result = Image.open(BytesIO(thumbnail(png((0, 0, 0, 0), (20, 20), "RGBA"))))
    assert result.getpixel((10, 10)) == (255, 255, 255)


def test_patient_update_is_sent_even_when_photo_links_are_unavailable(intake, store):
    from unittest.mock import Mock
    intake.command("/label")
    send_photo(intake, 1)
    for index in range(5):
        intake.command(f"/row {index + 1}")
        send_photo(intake, 10 + index)
    intake.command("/edit d5 | Glucomine F.C. 500mg | 1 | evening | after")
    for drug in intake.draft().drugs:
        intake.save_draft(intake.draft(), confirm={drug.drug_id})
    draft = intake.draft()
    assert "Approved" in intake.approve(f"approve={draft.schedule_id}:{draft.version}")
    bot = intake.bot
    bot.base_url = lambda: None  # photo links cannot be built right now
    bot.push = Mock()
    from datetime import datetime
    from line_bot import TAIPEI
    bot.tick(datetime.now(TAIPEI))
    user, message, key = bot.push.call_args.args
    assert user == PATIENT and "/medicines/medicines/" in key and "照顧者已更新藥單" in str(message)
    assert store.get(intake.family, "patient_update") is None


def test_tesseract_runs_at_the_lowest_cpu_priority(monkeypatch):
    import subprocess
    from f1_prepare import ocr_fallback
    seen = []

    def run(args, **kwargs):
        seen.append(kwargs)
        return subprocess.CompletedProcess(args, 1, b"", b"")

    monkeypatch.setattr(ocr_fallback.subprocess, "run", run)
    with pytest.raises(Exception):
        ocr_fallback.read_ocr(png())
    assert seen and all("preexec_fn" in kwargs for kwargs in seen)
