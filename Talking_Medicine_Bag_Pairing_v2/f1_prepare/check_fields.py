"""Normalize one extraction before it enters the shared integer-dose Schedule."""
import re
import unicodedata

from f1_prepare.names import strength
from f1_prepare.ocr_fallback import NUMBER, chinese_number


def check_fields(raw):
    drug = raw.model_copy(deep=True)
    flags = list(getattr(drug, "reader_flags", []))
    text = unicodedata.normalize("NFKC", re.sub(r"\s+", "", drug.instructions or ""))
    for field in ("pills_per_dose", "slots", "meal", "color", "shape"):
        if field in flags:
            setattr(drug, field, None)
    if not drug.name.strip():
        raise ValueError("Missing medicine name; review the original label.")
    if not strength(drug.name):
        flags.append("strength missing or unclear")
    if drug.pills_per_dose is None or drug.pills_per_dose < 1:
        drug.pills_per_dose = None
        flags.append("quantity per dose missing or invalid")
    if re.search(r"半|\d\s*[/⁄～~-]\s*\d|\d+\.\d+|隔日|每[週周]|交替|遞減|漸減", text):
        drug.pills_per_dose = drug.slots = None
        flags.append("fractional or complex directions: review printed instructions")
    if re.search("PRN|必要時|需要時|疼痛時|按需", text, re.I):
        drug.slots = None
        flags.append("as needed: confirm directions before scheduling")
    counts = [chinese_number(n) for n in re.findall(rf"(?:每日|每天|一日|日服)({NUMBER})次", text)]
    codes = re.findall(r"(?<![A-Z])(QD|BID|TID|QID)(?![A-Z])", (drug.instructions or "").upper())
    counts.extend({"QD": 1, "BID": 2, "TID": 3, "QID": 4}[code] for code in codes)
    counts.extend({"once": 1, "twice": 2, "three times": 3, "four times": 4}[word.lower()] for word in
                  re.findall(r"\b(once|twice|three times|four times) (?:daily|a day)\b", drug.instructions or "", re.I))
    if len(set(counts)) == 1 and counts[0] and counts[0] > 0 and not any(
        "complex directions" in f or "as needed" in f for f in flags
    ):
        flags.append(f"printed daily frequency: {counts[0]}")
    elif counts:
        flags.append("daily frequency requires review")
    if getattr(drug, "_ocr_frequency", None) and not counts:
        flags.append(f"printed daily frequency: {drug._ocr_frequency}")
    if drug.slots:
        frequency_only = re.fullmatch(r"(?:每日|每天|一日|日服)" + NUMBER + r"次|BID|TID|QID|QD", text, re.I)
        if frequency_only:
            drug.slots = None
            flags.append("frequency alone does not identify a time slot")
        elif len(set(drug.slots)) != len(drug.slots) or any(n != len(drug.slots) for n in counts):
            drug.slots = None
            flags.append("frequency conflicts with printed slots")
    if not drug.slots:
        flags.append("fixed time slots missing or unclear")
    if drug.meal is None or (re.search("[飯餐]前", text) and re.search("[飯餐]後", text)):
        drug.meal = None
        flags.append("meal timing missing or unclear")
    return drug, flags
