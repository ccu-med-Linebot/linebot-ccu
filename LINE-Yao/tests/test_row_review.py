from io import BytesIO

import httpx
import pytest
from PIL import Image

from conftest import make_bot, make_family, png
from f1_prepare import tfda_photos
from f1_prepare.vlm import RawDrug
from line_intake import CaregiverIntake

LABEL = [
    RawDrug(name="Amlodipine Sandoz 5mg", pills_per_dose=1, slots=["morning"], meal="after", color=None, shape=None),
    RawDrug(name="Omezol Cap. 20mg", pills_per_dose=1, slots=["morning", "evening"], meal="before", color=None, shape=None),
    RawDrug(name="保栓通膜衣錠75毫克", pills_per_dose=1, slots=["noon"], meal="after", color=None, shape=None),
    RawDrug(name="降壓寧錠 10mg", pills_per_dose=1, slots=["bedtime"], meal="none", color=None, shape=None),
    RawDrug(name="Glucomine F.C. 500mg", pills_per_dose=None, slots=["evening"], meal="after", color=None, shape=None),
]


def footer(card):
    return [button["action"] for button in card["contents"]["footer"]["contents"]]


@pytest.fixture
def intake(store, monkeypatch):
    bot = make_bot(store, make_family(store))
    intake = CaregiverIntake(bot)
    intake.command("/en")
    fetched = []

    def fetch(url):
        fetched.append(url)
        return png("white", (80, 60), "RGBA")

    monkeypatch.setattr("line_intake.vlm.mode", lambda: "gemini")
    monkeypatch.setattr("line_intake.vlm.extract_drugs", lambda _: LABEL)
    monkeypatch.setattr(intake, "download", lambda _: png("#E9C98F"))
    monkeypatch.setattr(tfda_photos, "fetch", fetch)
    intake.fetched = fetched
    return intake


def test_five_medicine_label_is_checked_one_row_at_a_time(intake, store):
    intake.command("/label")
    row = intake.image({"id": "1", "contentProvider": {"type": "line"}})
    assert row["altText"] == "2 · Row 1 of 5"
    assert "Found 5 medicines. 4 have a TFDA reference photo." in str(row)
    assert "TFDA reference photo: check it matches" in str(row)
    draft = intake.draft()
    photos = store.photos(intake.family, draft.schedule_id)
    assert {d.drug_id for d in draft.drugs if d.verified} == {"d1", "d2", "d3", "d5"}
    assert {k for k, v in photos.items() if v["source"] == "tfda"} == {"d1", "d2", "d3", "d5"}
    assert "d4" not in photos and len(intake.fetched) == 4

    # Confirm all is not offered until every row is checked.
    summary = intake.command("/summary")
    assert footer(summary)[0]["text"] == "/review"
    assert "approve=" not in str(summary)

    first = footer(row)[0]
    assert first["data"].startswith("row=confirm:") and first["data"].endswith(":d1")
    row = intake.handle({"type": "postback", "postback": {"data": first["data"]}})
    assert row["altText"] == "2 · Row 2 of 5"
    row = intake.handle({"type": "postback", "postback": {"data": footer(row)[0]["data"]}})
    row = intake.handle({"type": "postback", "postback": {"data": footer(row)[0]["data"]}})
    assert row["altText"] == "2 · Row 4 of 5"
    assert "Not matched in the TFDA list" in str(row)
    assert footer(row)[0]["text"] == "/pill-draft d4"  # no TFDA photo: ask for one
    row = intake.command("/row 5")
    assert "Dose: missing" in str(row)
    assert footer(row)[0]["data"].endswith(":d5:choose")  # incomplete: no confirm button, edit first

    attempt = intake.approve(f"approve={intake.draft().schedule_id}:{intake.draft().version}")
    assert "missing" in attempt.lower() or "Fill in" in attempt


def test_rename_rechecks_tfda_and_replaces_only_a_tfda_photo(intake, store):
    intake.command("/label")
    intake.image({"id": "1", "contentProvider": {"type": "line"}})
    sid = intake.draft().schedule_id
    store.put_photo(intake.family, sid, "d2", png("blue"), source="caregiver")
    intake.command("/edit d1 | 降壓寧錠 10mg | 1 | morning | after")
    draft = intake.draft()
    assert not draft.drugs[0].verified
    assert "d1" not in store.photos(intake.family, sid)  # the TFDA photo no longer fits
    intake.command("/edit d2 | Amlodipine Sandoz 5mg | 1 | morning | after")
    assert intake.draft().drugs[1].verified
    assert store.photos(intake.family, sid)["d2"]["source"] == "caregiver"  # the caregiver's own photo stays


def test_tfda_photo_is_cached_by_permit(intake, store):
    for message_id in ("1", "2"):
        intake.command("/label")
        intake.image({"id": message_id, "contentProvider": {"type": "line"}})
    assert len(intake.fetched) == 4  # the second label reused the cached photos


def test_tfda_photo_links_must_be_on_the_tfda_host():
    assert tfda_photos.allowed("https://mcp.fda.gov.tw/insert/shapeImg/abc?c=o")
    assert not tfda_photos.allowed("http://mcp.fda.gov.tw/insert/shapeImg/abc")
    assert not tfda_photos.allowed("https://mcp.fda.gov.tw.evil.example/x")
    assert not tfda_photos.allowed("https://user@mcp.fda.gov.tw/x")
    with pytest.raises(ValueError):
        tfda_photos.fetch("https://169.254.169.254/latest/meta-data")


def test_tfda_download_failure_falls_back_to_asking_for_a_photo(store, monkeypatch):
    bot = make_bot(store, make_family(store))
    intake = CaregiverIntake(bot)
    monkeypatch.setattr("line_intake.vlm.mode", lambda: "gemini")
    monkeypatch.setattr("line_intake.vlm.extract_drugs", lambda _: LABEL[:1])
    monkeypatch.setattr(intake, "download", lambda _: png())

    def offline(url):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(tfda_photos, "fetch", offline)
    intake.command("/label")
    row = intake.image({"id": "1", "contentProvider": {"type": "line"}})
    assert footer(row)[0]["text"] == "/pill-draft d1"


def test_transparent_tfda_photos_get_a_white_background():
    from f1_prepare.images import thumbnail
    result = Image.open(BytesIO(thumbnail(png((0, 0, 0, 0), (20, 20), "RGBA"))))
    assert result.getpixel((10, 10)) == (255, 255, 255)
