"""Fill review fields only for an unambiguous printed drug identity."""
import re
import unicodedata

from f1_prepare import ocr_fallback
from f1_prepare.check_fields import check_fields
from f1_prepare.vlm import ReaderDrug, VLMError


def key(name):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or "")).casefold()


def frequency(flags):
    return next((int(f.split(": ")[1]) for f in flags if re.fullmatch(r"printed daily frequency: [1-9]\d*", f)), None)


def fill_gaps(drugs, image):
    result = list(drugs)
    candidates = None
    for i, raw in enumerate(drugs):
        checked, flags = check_fields(raw)
        if any("complex" in f or "as needed" in f or "conflict" in f or "requires review" in f for f in flags):
            continue
        missing = [field for field in ("pills_per_dose", "meal") if getattr(checked, field) is None]
        needs_count = frequency(flags) is None
        if not missing and not needs_count:
            continue
        if candidates is None:
            try:
                candidates = ocr_fallback.read_ocr(image)
            except (ValueError, VLMError):
                return result
        names = {key(raw.name), key(getattr(raw, "printed_name_en", None))} - {""}
        matches = [c for c in candidates if key(c.name) in names]
        if len(matches) != 1 or any(key(matches[0].name) in {key(d.name), key(getattr(d,"printed_name_en",None))}
                                    for j,d in enumerate(drugs) if j != i):
            continue
        local, notes = check_fields(matches[0])
        if any("complex" in f or "as needed" in f or "conflict" in f for f in notes):
            continue
        merged = ReaderDrug.model_validate(raw.model_dump())
        result[i] = merged
        if any(getattr(checked,f) is not None and getattr(local,f) is not None and getattr(checked,f)!=getattr(local,f)
               for f in ("meal","pills_per_dose","slots")) or (frequency(flags) and frequency(notes) and frequency(flags)!=frequency(notes)):
            merged.reader_flags.append("OCR 與 AI 的結果不一致，請核對原藥袋。")
            continue
        for field in missing:
            if getattr(local,field) is not None:
                setattr(merged,field,getattr(local,field))
                merged.reader_flags = [f for f in merged.reader_flags if f != field]
                merged.reader_flags.append("OCR 補讀：" + {"meal":"用餐關係","pills_per_dose":"每次用量"}[field])
        count = frequency(notes)
        if needs_count and count and (not checked.slots or len(set(checked.slots)) == count):
            merged._ocr_frequency = count
            merged.reader_flags.append("OCR 補讀：每日次數")
    return result
