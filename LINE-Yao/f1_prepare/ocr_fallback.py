"""Local reader adapted from Sam's command-line Tesseract prototype."""
from pathlib import Path
import os
import re
import subprocess
import unicodedata

from f1_prepare.vlm import ReaderDrug, VLMError

NAME = re.compile(r"^\s*(?:藥\s*品\s*名\s*稱|藥\s*名|品\s*名|Medicine name|Drug name)\s*[:：]\s*(.*)$", re.I)
NUMBER = r"[0-9零一二兩三四五六七八九十]+"
DIGITS = dict(zip("零一二三四五六七八九", range(10)), 兩=2)
SLOT_WORDS = {"早上": "morning", "早晨": "morning", "中午": "noon", "晚上": "evening", "睡前": "bedtime"}


def chinese_number(token):
    if token.isdecimal():
        return int(token)
    if token in DIGITS:
        return DIGITS[token]
    match = re.fullmatch(r"([一二兩三四五六七八九]?)十([一二三四五六七八九]?)", token)
    if match:
        return 10 * DIGITS.get(match[1], 1) + DIGITS.get(match[2], 0)
    return None


def parse_text(text):
    if "�" in text:
        raise ValueError("OCR returned an unreadable character; retake the photo.")
    # Accept explicitly labelled blocks. Unknown lines may belong to a second medicine.
    drugs = []
    for line in text.splitlines():
        if not line.strip():
            continue
        compact_line = re.sub(r"\s+", "", line)
        if re.fullmatch(r".{1,40}(醫院|診所|藥局)|(?:姓名|病歷號|就診日期|領藥日期|總量|天數)[:：].+", compact_line):
            continue
        # OCR may omit the colon or put the name on the same line as instructions.
        line = re.sub(r"^(藥品名稱|藥名|品名)\s+(?=[^:：\s])", r"\1：", line.strip())
        header = NAME.fullmatch(line)
        if header:
            parts = re.split(r"\s+(?=(?:用法用量|每次|每日|每天))", header[1].strip(), maxsplit=1)
            name = parts[0]
            if not name or re.search(r"[:：□☑�]|每次|每日", name):
                raise ValueError("Unreadable medicine name; review the original photo.")
            drugs.append((name, parts[1:]))
        elif drugs:
            drugs[-1][1].append(line.strip())
        else:
            raise ValueError("Unrecognized label layout; review the original photo.")

    result = []
    for name, lines in drugs:
        raw = ReaderDrug(name=name, pills_per_dose=None, slots=None, meal=None, color=None, shape=None)
        raw.reader_flags.append("OCR transcription: compare with the original label, including checkboxes.")
        evidence = []
        doses, meals, slots = set(), set(), []
        unresolved = False
        for line in lines:
            english = re.fullmatch(r"(\d+) tablets? per dose,? (once|twice|three times) daily,? (before|after) meals", line, re.I)
            if english:
                doses.add(int(english[1]))
                meals.add(english[3].lower())
                evidence.append(line)
                continue
            compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", line))
            compact = re.sub(r"^(?:用法用量|用法|服法):?", "", compact)
            compact = re.sub(r"(?<=.)(?=每次|每日|飯前|飯後|餐前|餐後|睡前|中午|晚上|早上|必要時|需要時)", "，", compact)
            for word in re.split(r"[，,、;；。]+", compact):
                if not word:
                    continue
                dose = re.fullmatch(rf"(?:每次|一次)(?:服用|吃|口服)?({NUMBER})(?:錠|片|粒|顆)", word)
                if dose:
                    doses.add(chinese_number(dose[1]))
                elif word in ("飯前", "餐前", "飯後", "餐後"):
                    meals.add("before" if word.endswith("前") else "after")
                elif word in SLOT_WORDS:
                    slots.append(SLOT_WORDS[word])
                elif not re.fullmatch(rf"(?:每日|每天|一日|日服){NUMBER}次|必要時|需要時|每次半錠", word):
                    unresolved = True
            evidence.append(line)
        if unresolved:
            # A damaged header or unknown table row can move directions to another drug.
            raise ValueError("Unrecognized OCR row; review or retake the label photo.")
        raw.instructions = "，".join(evidence) or None
        if len(doses) > 1:
            raw.reader_flags.append("conflicting quantities in the printed directions")
        if len(meals) > 1:
            raw.reader_flags.append("conflicting meal timing")
        if len(doses) == 1:
            raw.pills_per_dose = doses.pop()
        if len(meals) == 1:
            raw.meal = meals.pop()
        raw.slots = list(dict.fromkeys(slots)) or None
        result.append(raw)
    if not drugs and text.strip():
        raise ValueError("No labelled medicine name found. Crop the medicine section or use Gemini.")
    return result


def bilingual_directions(text):
    """Read the contiguous English directions from a single labelled medicine bag."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    names = [line for line in lines if re.match(r"^Drug Name:", line, re.I)]
    starts = [i for i, line in enumerate(lines) if line.lower() == "administration: oral"]
    if len(names) != 1 or len(starts) != 1:
        return None
    name = names[0].split(":", 1)[1].strip()
    i = starts[0]
    if not name or lines.index(names[0]) >= i or i + 2 >= len(lines):
        return None
    timing = re.fullmatch(r"(Once|Twice|Three times|Four times) a day(?: (before|after) meals)?"
                          r"(?: \(((?:morning|noon|evening|bedtime)(?:, (?:morning|noon|evening|bedtime))*)\))?",
                          lines[i+1], re.I)
    dose = re.fullmatch(r"Dosage:\s*([1-9][0-9]*) tablet(?:s|\(s\))? each time", lines[i+2], re.I)
    if not timing or not dose:
        return None
    return [ReaderDrug(name=name, pills_per_dose=int(dose[1]), meal=timing[2].lower() if timing[2] else None,
                       slots=timing[3].lower().split(", ") if timing[3] else None,
                       color=None, shape=None, instructions=" ".join(lines[i+1:i+3]),
                       reader_flags=["OCR: compare the English directions with the original label."])]


class LayoutReview(ValueError):
    def __init__(self, message, text):
        super().__init__(message)
        self.text = text
        self.gemini_reason = None


# OCR is slow on a small server; run it at the lowest CPU priority so the bot keeps answering meanwhile.
LOW_PRIORITY = {"preexec_fn": lambda: os.nice(19)} if hasattr(os, "nice") else {}


def read_ocr(image):
    executable = os.environ.get("TESSERACT_PATH") or (r"D:\OCR\tesseract.exe" if Path(r"D:\OCR\tesseract.exe").is_file() else "tesseract")
    # The bilingual form has self-contained English headings. An English-only pass
    # keeps Chinese headers from displacing those headings in the OCR layout.
    try:
        english = subprocess.run([executable, "stdin", "stdout", "-l", "eng", "--psm", "6"],
                                 input=image, capture_output=True, timeout=50, **LOW_PRIORITY)
        if english.returncode == 0:
            matched = bilingual_directions(english.stdout.decode("utf-8", errors="replace"))
            if matched:
                return matched
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        proc = subprocess.run([executable, "stdin", "stdout", "-l", "chi_tra+eng", "--psm", "6"],
                              input=image, capture_output=True, timeout=50, **LOW_PRIORITY)
    except (OSError, subprocess.TimeoutExpired):
        raise VLMError("Local OCR unavailable or timed out.") from None
    if proc.returncode or b"Failed loading language" in proc.stderr:
        raise VLMError("Local OCR failed; check chi_tra and eng language data.")
    text = proc.stdout.decode("utf-8", errors="replace").strip()
    try:
        return bilingual_directions(text) or parse_text(text)
    except ValueError as error:
        raise LayoutReview(str(error), text) from None
