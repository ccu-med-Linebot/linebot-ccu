"""Tuned OCR extraction rules (`tesseract_tuned`) tuned on the 84 mock_digital OCR texts."""
import re
import sys
import unicodedata

from common import SAM

if str(SAM) not in sys.path:
    sys.path.insert(0, str(SAM))

from f1_prepare.ocr_fallback import NUMBER, SLOT_WORDS, chinese_number
from f1_prepare.vlm import ReaderDrug

# Category (e): drug anchors and header-only column lines
SEP = r"[\s_.\-﹣。]*"
ANCHOR = re.compile(
    rf"(?:藥{SEP}品{SEP}名{SEP}稱|藥{SEP}名|品{SEP}名|學{SEP}名|中{SEP}文{SEP}名{SEP}稱?|商{SEP}品{SEP}名|英{SEP}文{SEP}名|Drug\s*name|Medicine\s*name)\s*[:：﹕‥>]?\s*(.*)$",
    re.I,
)
SECONDARY_ANCHOR = re.compile(rf"^(?:學{SEP}名|中{SEP}文{SEP}名{SEP}稱?|商{SEP}品{SEP}名|英{SEP}文{SEP}名)\b", re.I)
HEADER_ONLY = re.compile(
    r"^(?:[/／|｜:：﹕‥.\sO0]*(?:含量|單位|數量|天份|天數|規格|用途|備註|Brand\s*Name|Contains|Unit|Quantity|Day))+[/／|｜:：﹕‥.\sO0]*(?:\S{1,2})?$",
    re.I,
)
PRODUCT = re.compile(r"(?i)TABLETS?|CAPSULES?|\bTAB\b|\bCAP\b|\d+(?:\.\d+)?\s*mg|錠|膠囊")
NON_DRUG_PRODUCT = re.compile(r"^(?:Administration|Dosage|Usage|Other\s*Instructions|注意事項|用法)", re.I)
NUMBERED_ROW = re.compile(r"^\s*(\d+)\s*[.．﹒]?\s*([A-Za-z].+)$")
PANEL_NOISE = re.compile(r"一日|間隔|小時|藥水|栓劑|栓創|外用|鼻噴|副作用|適應症|警語|注意|cc\b")
LATIN_STRENGTH = re.compile(r"[A-Za-z].*\d|\d.*[A-Za-z]")
LEGEND_WORDS = re.compile(r"早上|中午|晚上|睡前|飯前|飯後|Morning|Noon|Evening|Bedtime|Before\s*meals|After\s*meals", re.I)

# Category (b): dose phrases (Chinese + English + clinic table)
EN_DOSE_RE = re.compile(r"\b(\d+|1/2|0\.5)\s*(?:tablets?|capsules?|TAB|CAP)\s+each\s+(?:time|dose)\b", re.I)
EN_DOSE_PER_RE = re.compile(r"\b(\d+)\s+tablets?\s+per\s+dose\b", re.I)
ZH_DOSE_RE = re.compile(rf"(?:每次|一次|每回)(?:服用|吃|口服)?({NUMBER})(?:錠|片|粒|顆|包)")
ZH_FRAC_DOSE_RE = re.compile(r"(?:每次|一次|每回)(?:服用|吃|口服)?(?:半|0\.5|1/2)(?:錠|片|粒|顆|包)")
ZH_SLASH_DOSE_RE = re.compile(r"(?<![A-Za-z0-9.])(\d+)\s*(?:粒|顆|錠|片|包)\s*/\s*次")
TABLE_DOSE_RE = re.compile(r"(?<![A-Za-z0-9.])(\d+|0\.5|1/2)\s*/\s*(?:tab|cap)\b", re.I)

# Category (c) & (d): time and meal phrases
EN_TIME_RE = re.compile(r"\b(morning|noon|evening|bedtime)\b", re.I)
EN_MEAL_RE = re.compile(r"\b(before|after)\s+meals?\b|\b(AC|PC)\b", re.I)
SPLIT_WORDS_RE = re.compile(
    r"(?<=.)(?=每次|一次|每回|每日|每天|一日|飯前|飯後|餐前|餐後|睡前|中午|晚上|早上|早晚|三餐|每餐|必要時|需要時|\d+天|共\d+)|(?<=[A-Za-z0-9])(?=[早午晚])"
)
FREQ_ONLY_RE = re.compile(rf"^(?:每日|每天|一日|日服){NUMBER}次$")

TUNED_SLOTS = {
    **SLOT_WORDS,
    "早": "morning",
    "晨": "morning",
    "午": "noon",
    "晚": "evening",
}


def normalize_cjk_line(line: str) -> str:
    """Category (a): NFKC and collapse spaces adjacent to CJK characters."""
    s = unicodedata.normalize("NFKC", line).strip()
    s = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff0-9])", "", s)
    s = re.sub(r"(?<=[0-9])\s+(?=[\u4e00-\u9fff])", "", s)
    return s


def fix_ocr_confusions(text: str) -> str:
    """Category (a): single-char OCR confusion map applied only inside dose/freq/meal phrases."""
    s = re.sub(r"(每|一|兩|二|三|四)[欣灰災欠亢]", r"\1次", text)
    s = re.sub(rf"((?:每次|一次|每回)[0-9半]+)[粘粹]", r"\1粒", s)
    s = re.sub(r"((?:每次|一次|每回))年([粒顆錠片])", r"\1半\2", s)
    s = re.sub(r"([飯餐])從", r"\1後", s)
    s = re.sub(r"三[筱饕]", "三餐", s)
    s = re.sub(r"睽前", "睡前", s)
    return s


def is_legend_line(line: str) -> bool:
    """Category (c)/(d): ignore unticked pictogram legend row (3+ time/meal labels on one line)."""
    return len(LEGEND_WORDS.findall(line)) >= 3


def pick_best_name(candidates: list[tuple[bool, str]]) -> str:
    """Category (e): prefer non-generic row with Latin letters + strength, else any Latin+strength, else last."""
    non_generic = [c for is_gen, c in candidates if not is_gen]
    all_cands = [c for _, c in candidates]
    for c in non_generic:
        if LATIN_STRENGTH.search(c):
            return c
    for c in all_cands:
        if LATIN_STRENGTH.search(c):
            return c
    return all_cands[-1]


def parse_tuned(text: str | None) -> list[ReaderDrug]:
    """Extract ReaderDrug items from raw OCR text using general tuned rules (a)-(e)."""
    if not text:
        return []
    lines = [normalize_cjk_line(line) for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    # Category (e): numbered table (e.g. clinic table with 1.DrugName ...)
    numbered = []
    for i, line in enumerate(lines):
        m = NUMBERED_ROW.match(line)
        if (
            m
            and PRODUCT.search(m.group(2))
            and not NON_DRUG_PRODUCT.match(m.group(2))
            and not EN_DOSE_RE.search(line)
            and not EN_DOSE_PER_RE.search(line)
        ):
            numbered.append((i, m.group(2).strip()))

    if numbered:
        drugs = []
        for idx, name in numbered:
            row_lines = [lines[idx]]
            if idx + 1 < len(lines) and not NUMBERED_ROW.match(lines[idx + 1]) and not PANEL_NOISE.search(lines[idx + 1]):
                row_lines.append(lines[idx + 1])
            doses, meals, slots = _extract_fields(row_lines)
            pills = next(iter(doses)) if len(doses) == 1 else None
            meal = next(iter(meals)) if len(meals) == 1 else None
            slot_list = list(dict.fromkeys(slots)) or None
            drugs.append(ReaderDrug(name=name, pills_per_dose=pills, slots=slot_list, meal=meal, color=None, shape=None))
        return drugs

    # Category (e): ANCHOR path with header-skipping and companion-name merging
    raw_anchors = []
    for i, line in enumerate(lines):
        m = ANCHOR.search(line)
        if m:
            rem = m.group(1).strip()
            if HEADER_ONLY.match(rem):
                j = i + 1
                while j < len(lines) and (HEADER_ONLY.match(lines[j]) or re.match(r"^(?:Brand\s*Name|Contains)\b", lines[j], re.I)):
                    j += 1
                name = lines[j] if j < len(lines) else ""
                if name:
                    raw_anchors.append((i, j, name, False, False))
            else:
                if not rem:
                    rem = lines[i + 1] if i + 1 < len(lines) else ""
                is_sec = bool(SECONDARY_ANCHOR.match(line))
                is_gen = bool(re.match(rf"^學{SEP}名\b", line))
                raw_anchors.append((i, i, rem, is_sec, is_gen))
                if is_sec:
                    for k in range(i + 1, min(i + 4, len(lines))):
                        if re.match(r"^(?:總量|外觀|適應症|副作用|用法)", lines[k]):
                            break
                        if PRODUCT.search(lines[k]) and not ANCHOR.search(lines[k]) and not NON_DRUG_PRODUCT.match(lines[k]):
                            raw_anchors.append((i, k, lines[k], True, False))

    drug_starts = []
    if raw_anchors:
        groups = []
        for start_idx, end_idx, name, is_sec, is_gen in raw_anchors:
            if groups and (end_idx <= groups[-1][1] + 2 or is_sec):
                groups[-1][1] = max(groups[-1][1], end_idx)
                groups[-1][2].append((is_gen, name))
            else:
                groups.append([start_idx, end_idx, [(is_gen, name)]])
        drug_starts = [(g[0], pick_best_name(g[2])) for g in groups]
    else:
        for i, line in enumerate(lines):
            if PRODUCT.search(line) and not NON_DRUG_PRODUCT.match(line):
                drug_starts.append((i, line))

    if not drug_starts:
        return []

    drugs = []
    for k, (start_idx, name) in enumerate(drug_starts):
        block_start = 0 if k == 0 else start_idx
        block_end = drug_starts[k + 1][0] if k + 1 < len(drug_starts) else len(lines)
        block = lines[block_start:block_end]
        doses, meals, slots = _extract_fields(block)
        pills = next(iter(doses)) if len(doses) == 1 else None
        meal = next(iter(meals)) if len(meals) == 1 else None
        slot_list = list(dict.fromkeys(slots)) or None
        drugs.append(ReaderDrug(name=name, pills_per_dose=pills, slots=slot_list, meal=meal, color=None, shape=None))
    return drugs


def _extract_fields(block: list[str]):
    doses, meals, slots = set(), set(), []
    for line in block:
        if is_legend_line(line):
            continue

        for m in EN_DOSE_RE.finditer(line):
            tok = m.group(1)
            doses.add(None if tok in ("1/2", "0.5") else int(tok))
        for m in EN_DOSE_PER_RE.finditer(line):
            doses.add(int(m.group(1)))
        for m in TABLE_DOSE_RE.finditer(line):
            tok = m.group(1)
            doses.add(None if tok in ("1/2", "0.5") else int(tok))

        for m in EN_TIME_RE.finditer(line):
            slots.append(m.group(1).lower())
        for m in EN_MEAL_RE.finditer(line):
            tok = (m.group(1) or m.group(2)).upper()
            meals.add("before" if tok in ("BEFORE", "AC") else "after")

        compact = fix_ocr_confusions(re.sub(r"\s+", "", unicodedata.normalize("NFKC", line)))
        compact = re.sub(r"^(?:用法用量|用法|服法):?", "", compact)
        compact = SPLIT_WORDS_RE.sub("，", compact)
        for word in re.split(r"[，,、;；。.:：﹕()（）]+", compact):
            word = re.sub(r"(?:各[一兩二三四]次|服用)+$", "", word)
            if not word or FREQ_ONLY_RE.fullmatch(word):
                continue
            if ZH_FRAC_DOSE_RE.fullmatch(word):
                doses.add(None)
                continue
            dose = ZH_DOSE_RE.fullmatch(word) or ZH_SLASH_DOSE_RE.fullmatch(word)
            if dose:
                val = chinese_number(dose[1])
                if val is not None:
                    doses.add(val)
                continue
            if word in ("飯前", "餐前", "飯後", "餐後"):
                meals.add("before" if word.endswith("前") else "after")
            elif word == "早晚":
                slots.extend(("morning", "evening"))
            elif word in ("三餐", "每餐", "每日三餐", "每天三餐", "一天三餐"):
                slots.extend(("morning", "noon", "evening"))
            elif word in TUNED_SLOTS:
                slots.append(TUNED_SLOTS[word])

    if None in doses:
        doses = set()
    return doses, meals, slots
