"""Bag photo -> list[RawDrug]. The only place F1 talks to a model.

`extract_drugs` is the whole interface; swap the model by changing this file only.
VLM=fixture is demo mode: the photo is ignored and data/demo_extraction.json comes back.

Diagnose a real photo (nothing is saved):
    uv run python -m f1_prepare.vlm PHOTO          # raw extraction + TFDA result per drug
    uv run python -m f1_prepare.vlm --list-models  # Flash-Lite models this key can use
Free-tier limits are per model, so GEMINI_MODELS lists several; a used-up model is skipped until
the reset time Google gives (see quota.py).
"""

import httpx
import io
import json
import logging
import os
from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from contract.schema import Meal, Slot
from f1_prepare import quota

ROOT = Path(__file__).resolve().parent.parent
# Tried in order when GEMINI_MODELS is not set. Each has its own free-tier quota.
DEFAULT_MODELS = ("gemini-3.5-flash-lite",)
DEMO_EXTRACTION = Path(__file__).parent / "data" / "demo_extraction.json"
TIMEOUT_MS = 45_000  # per model; a normal answer takes 5-10 s
log = logging.getLogger("f1_prepare.vlm")

PROMPT = """You read photos of Taiwanese drug bags, prescriptions and medication lists (藥袋、處方箋、藥單).
Return every medicine listed as JSON that matches the schema.

Rules:
- Copy the drug name exactly as printed, including strength (for example "Amlodipine 5mg").
- If a field is not explicitly printed, return null. Never infer a dose, time or meal rule
  from the drug type, and never fill a field with a typical value.
- If the bag says the dose follows the prescription (or similar) instead of giving a number,
  return null for that field.
- pills_per_dose: tablets or capsules per dose ("1#", "1粒", "1顆", "1錠", "1 tab" = 1).
  Return null for fractions such as "1/2" or "半顆", and for doses given only in mg or ml.
- Times: map printed times to "morning", "noon", "evening", "bedtime".
  Only explicit times or clearly marked slots count. BID/TID/QID or a frequency alone
  gives no slots. PRN, complex directions and ambiguous ticks give null.
- Meal: "before" (AC, 飯前), "after" (PC, 飯後), "none" (when the bag says it doesn't matter),
  or null if not printed. Example: "1# TID PC" = 1 pill, slots null, after.
- instructions: the usage text for this medicine copied exactly as printed (for example "1# TID PC"
  or "每日三次 每次1顆 飯後"), or null if there is none.
- printed_name_en: copy the complete English drug name including strength if printed alongside the same medicine, else null. Never translate a name.
- Appearance: copy the printed color and shape words, translated to English.
- reader_flags: list uncertain field names only (name, strength, pills_per_dose, slots, meal, color, shape). For each uncertain value return null.
- Ignore patient name, pharmacy details, barcodes and warnings."""


class RawDrug(BaseModel):
    name: str
    pills_per_dose: int | None
    slots: list[Slot] | None
    meal: Meal | None
    color: str | None
    shape: str | None
    instructions: str | None = None


class ReaderDrug(RawDrug):
    printed_name_en: str | None = None
    reader_flags: list[str] = Field(default_factory=list)


class BagExtraction(BaseModel):
    drugs: list[ReaderDrug]


class VLMUnavailable(RuntimeError):
    """No API key: the extract endpoint answers 503."""


class VLMError(RuntimeError):
    """The model call failed or gave nothing usable: the extract endpoint answers 502."""


class VLMQuota(VLMError):
    """Every model in the chain is at its free-tier limit: the extract endpoint answers 429."""

    def __init__(self, message: str, retry_after: float):
        super().__init__(message)
        self.retry_after = retry_after


def mode() -> Literal["demo", "gemini", "no_key"]:
    if os.environ.get("VLM") == "fixture":
        return "demo"
    return "gemini" if os.environ.get("GEMINI_API_KEY") else "no_key"


def model_chain() -> list[str]:
    """GEMINI_MODELS (comma-separated, in order) if set; otherwise GEMINI_MODEL, then the defaults."""
    if listed := [m.strip() for m in os.environ.get("GEMINI_MODELS", "").split(",") if m.strip()]:
        return list(dict.fromkeys(listed))
    one = (os.environ.get("GEMINI_MODEL") or "").strip()  # .env may hold an empty GEMINI_MODEL=
    return list(dict.fromkeys([one, *DEFAULT_MODELS] if one else DEFAULT_MODELS))


def image_mime(image_bytes: bytes) -> str:
    """MIME type of a JPEG, PNG or WebP photo; ValueError for anything else."""
    try:
        fmt = Image.open(io.BytesIO(image_bytes)).format
    except OSError:
        raise ValueError("the upload is not an image")
    if fmt not in ("JPEG", "PNG", "WEBP"):
        raise ValueError(f"unsupported image format {fmt}; send JPEG, PNG or WebP")
    return f"image/{fmt.lower()}"


def _client():
    from google import genai
    from google.genai import types

    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise VLMUnavailable("GEMINI_API_KEY is not set (put it in .env)")
    # No SDK retries: a busy or used-up model is skipped and the next one in the chain is asked instead.
    return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))


def _key_rejected(e) -> bool:
    return e.code in (401, 403) or (e.code == 400 and "API key" in str(e.message or ""))


def _ask(client, model: str, image_bytes: bytes) -> list[RawDrug]:
    from google.genai import types

    response = client.models.generate_content(
        model=model,
        contents=[types.Part.from_bytes(data=image_bytes, mime_type=image_mime(image_bytes)), PROMPT],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=BagExtraction.model_json_schema(),
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,  # small print on bags
        ),
    )
    if not response.text:
        raise VLMError("the model returned no answer")
    try:
        return BagExtraction.model_validate_json(response.text).drugs
    except ValidationError as e:
        raise VLMError("the model's answer did not fit the schema") from e


_results = quota.ResultCache()


def _gemini(image_bytes: bytes) -> list[RawDrug]:
    """Try each model in the chain, skipping those still at their limit."""
    from google.genai import errors

    if (cached := _results.get(image_bytes)) is not None:
        log.info("same photo as a recent upload: reusing that answer, no Gemini request")
        return cached
    client = _client()  # must stay referenced until the call returns (the SDK closes it on garbage collection)
    chain, cool, bad_answer = model_chain(), quota.cooldowns(), None
    for model in chain:
        if (wait := cool.remaining(model)) > 0:
            log.info("skipping %s: at its limit for another %s", model, quota.human(wait))
            continue
        try:
            drugs = _ask(client, model, image_bytes)
        except errors.APIError as e:
            if _key_rejected(e) and e.code != 403:
                raise VLMError("Gemini API key rejected; check GEMINI_API_KEY in .env") from e
            if e.code in (403, 404):
                bad_answer = VLMError(f"{model}: access denied or model unavailable (HTTP {e.code})")
                log.warning("%s", bad_answer)
                continue
            wait = quota.cooldown_for(e.code, e.details)
            cool.block(model, wait)
            log.warning("%s unavailable (%s %s); skipping it for %s", model, e.code, e.status, quota.human(wait))
            continue
        except (httpx.TransportError, TimeoutError):
            bad_answer = VLMError(f"{model}: network error or timeout")
            continue
        except VLMError as e:  # an empty or malformed answer: another model may do better
            log.warning("%s gave no usable answer: %s", model, e)
            bad_answer = e
            continue
        log.info("read with %s", model)
        _results.put(image_bytes, drugs)
        return drugs
    if bad_answer:
        raise bad_answer
    wait = min(cool.remaining(m) for m in chain)
    raise VLMQuota(f"all {len(chain)} Gemini models are at their free-tier limit; "
                   f"the next one is free again in {quota.human(wait)}", wait)


def _fixture(_image_bytes: bytes) -> list[RawDrug]:
    return BagExtraction.model_validate(json.loads(DEMO_EXTRACTION.read_text(encoding="utf-8"))).drugs


def extract_drugs(image_bytes: bytes) -> list[RawDrug]:
    from f1_prepare.ocr_fallback import LayoutReview, read_ocr

    if mode() == "demo":
        return _fixture(image_bytes)
    image_mime(image_bytes)
    reason = None
    if mode() == "gemini":
        try:
            drugs = _gemini(image_bytes)
            if drugs and all(d.name.strip() and "name" not in getattr(d, "reader_flags", []) and (d.pills_per_dose is None or d.pills_per_dose >= 1) for d in drugs):
                from f1_prepare.supplement import fill_gaps
                return fill_gaps(drugs, image_bytes)
            reason = "no usable medication fields"
        except (VLMError, VLMUnavailable) as error:
            reason = str(error)
        except (httpx.TransportError, TimeoutError, ImportError) as error:
            reason = type(error).__name__
        log.warning("Gemini: %s; trying local OCR", reason)
    try:
        return read_ocr(image_bytes)
    except LayoutReview as error:
        error.gemini_reason = reason
        raise
    except (ValueError, VLMError) as error:
        if reason:
            raise type(error)(f"Gemini: {reason}. OCR: {error}") from None
        raise


def main() -> None:
    import argparse
    import time

    from dotenv import load_dotenv

    

    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(description="Run bag extraction on one photo and print the result.")
    ap.add_argument("photo", nargs="?", type=Path)
    ap.add_argument("--list-models", action="store_true")
    args = ap.parse_args()

    if args.list_models:
        client = _client()  # keep a reference: the SDK closes its connection when the Client is garbage-collected
        for m in client.models.list():
            if "flash-lite" in m.name and "tts" not in m.name:
                print(m.name.removeprefix("models/"))
        return
    if not args.photo:
        ap.error("give a photo, or --list-models")

    logging.basicConfig(level=logging.INFO, format="  %(message)s")
    for noisy in ("httpx", "httpx2", "google_genai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    print(f"mode: {mode()}   models, in order: {', '.join(model_chain())}")
    start = time.perf_counter()
    try:
        drugs = extract_drugs(args.photo.read_bytes())
    except (VLMError, VLMUnavailable, ValueError) as e:
        raise SystemExit(f"FAILED: {e}")
    print(f"{len(drugs)} drugs in {time.perf_counter() - start:.1f} s\n")



if __name__ == "__main__":
    main()
