"""Prototypes of all seven label formats (F1-F7), sharing one drug pool, one set of direction
rules and one set of ground-truth rules (PLAN.md: only what is printed; lenient meal-anchored
slots; fractions -> blank pills). Layouts and institution names copy public sample bags; people,
addresses and phone numbers are masked; every label carries a red MOCK footer.

Usage: python src/generate_labels.py [--seed N] [--out-dir DIR] [--exclude-gt CSV]
"""
import json
import math
import random
import re
import sys
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_DIR = Path("C:/Windows/Fonts")
_cache = {}


def font(name, size):
    key = (name, size)
    if key not in _cache:
        _cache[key] = ImageFont.truetype(str(FONT_DIR / name), size)
    return _cache[key]


MING, KAI, JH, JHB = "mingliu.ttc", "kaiu.ttf", "msjh.ttc", "msjhbd.ttc"
INK = (30, 30, 30)
GREY = (120, 120, 120)
RED = (200, 30, 30)
MOCK = "MOCK LABEL – FOR TESTING ONLY / 測試用範例，非真實處方"

# ---------------------------------------------------------------- directions + ground truth
SLOT_FULL = {"morning": "早上", "noon": "中午", "evening": "晚上", "bedtime": "睡前"}
SLOT_SHORT = {"morning": "早", "noon": "午", "evening": "晚", "bedtime": "睡前"}
N_ZH = {1: "一", 2: "兩", 3: "三", 4: "四"}
N_EN = {1: "Once", 2: "Twice", 3: "Three times", 4: "Four times"}
MEAL_ZH = {"before": "飯前", "after": "飯後", None: ""}
MEAL_EN = {"before": "before meals", "after": "after meals", None: ""}
SLOT_SETS = [["morning"], ["noon"], ["evening"], ["bedtime"], ["morning", "evening"], ["morning", "noon"],
             ["evening", "bedtime"], ["morning", "bedtime"], ["morning", "noon", "evening"],
             ["morning", "noon", "evening", "bedtime"]]
# Fixed mix of direction types per 12 labels of one format (replaces random picks, so every
# format gets every type and per-format / per-type results stay comparable).
KIND_QUOTA_12 = {"explicit": 4, "three_meals": 2, "freq_only": 2, "half": 1, "prn": 1, "no_meal": 2}
# Kinds whose times are printed (so slots are graded). Only these may use the symbols-only style.
SLOTS_PRINTED = ("explicit", "three_meals", "half", "no_meal")


def kind_schedule(n, rng):
    """Direction types for n labels of one format: the 12-label quota scaled to n
    (largest remainder), then shuffled."""
    total = sum(KIND_QUOTA_12.values())
    raw = {k: v * n / total for k, v in KIND_QUOTA_12.items()}
    counts = {k: int(r) for k, r in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - counts[k], reverse=True)[: n - sum(counts.values())]:
        counts[k] += 1
    kinds = [k for k, c in counts.items() for _ in range(c)]
    rng.shuffle(kinds)
    return kinds


def make_direction(rng, kind, slots=None, meal="pick"):
    k = 1 if rng.random() < .8 else 2
    if slots is None:
        slots = ["morning", "noon", "evening"] if kind == "three_meals" else rng.choice(SLOT_SETS)
    if meal == "pick":
        meal = None if kind in ("prn", "no_meal") or slots == ["bedtime"] else rng.choice(["before", "after"])
    return dict(kind=kind, k=k, half=kind == "half", slots=slots, meal=meal,
                gt_pills=None if kind == "half" else k,
                gt_slots=slots if kind in SLOTS_PRINTED else None, gt_meal=meal)


def zh_timing(dr, short=False):
    n, meal = len(dr["slots"]), MEAL_ZH[dr["meal"]]
    if dr["kind"] == "three_meals":
        return f"每日三餐{meal}"
    if dr["kind"] == "freq_only":
        return f"一天{N_ZH[n]}次{meal}"
    if dr["kind"] == "prn":
        return "需要時服用"
    names = SLOT_SHORT if short else SLOT_FULL
    sep = "" if short and "bedtime" not in dr["slots"] else "、"
    return f"每日{N_ZH[n]}次 {sep.join(names[s] for s in dr['slots'])}{meal}"


def zh_dose(dr, unit="粒"):
    return f"每次半{unit}" if dr["half"] else f"每次{dr['k']}{unit}"


def en_timing(dr):
    n, meal = len(dr["slots"]), MEAL_EN[dr["meal"]]
    if dr["kind"] == "prn":
        return "Take as needed"
    if dr["kind"] == "three_meals":
        return f"Three times a day {meal} (breakfast, lunch, dinner)"
    base = f"{N_EN[n]} a day" + (f" {meal}" if meal else "")
    return base if dr["kind"] == "freq_only" else f"{base} ({', '.join(dr['slots'])})"


def en_dose(dr, unit):
    return f"1/2 {unit} each time" if dr["half"] else f"{dr['k']} {unit}{'s' if dr['k'] > 1 else ''} each time"


def quantity(dr, days):
    """Total dispensed. As-needed drugs get a fixed count so the total does not hint at a daily schedule."""
    if dr["kind"] == "prn":
        return "10"
    return f"{days * len(dr['slots']) * (0.5 if dr['half'] else dr['k']):g}"


# ---------------------------------------------------------------- drug pool + printed drug text
COLOR_ZH = {"white": "白色", "yellow": "黃色", "pink": "粉紅色", "red": "紅色", "orange": "橘色", "blue": "藍色",
            "green": "綠色", "brown": "棕色", "purple": "紫色", "gray": "灰色", "grey": "灰色", "black": "黑色",
            "clear": "透明", "transparent": "透明", "beige": "米色"}
SHAPE_ZH = {"round": "圓形", "circular": "圓形", "oval": "橢圓形", "oblong": "長橢圓形", "capsule": "膠囊",
            "rectangle": "長方形", "triangle": "三角形", "pentagon": "五角形", "hexagon": "六角形",
            "octagon": "八角形", "teardrop": "水滴形", "diamond": "菱形"}
RGB = {"white": (245, 245, 240), "yellow": (240, 210, 70), "pink": (240, 170, 190), "red": (200, 50, 50),
       "orange": (240, 150, 50), "blue": (80, 120, 200), "green": (90, 170, 100), "brown": (150, 100, 60),
       "purple": (150, 90, 170), "gray": (160, 160, 160), "grey": (160, 160, 160)}


def zh_words(text, table):
    if not text:
        return ""
    return "".join(table.get(w, w) for w in re.split(r"([/,+&\s]+)", text.lower()))


def load_pool(path):
    bad = ("INJ", "SOLUTION", "SYRUP", "CREAM", "OINT", "SUSP", "GRANULE", "POWDER")
    return [e for e in json.loads(Path(path).read_text(encoding="utf-8"))
            if e["name_zh"] and e["name_en"] and e["strength"] and e["shape"]
            and len(e["name_en"]) <= 40 and len(e["name_zh"]) <= 16
            and not any(b in e["name_en"].upper() for b in bad)]


def has_generic(e):
    g = (e.get("ingredient_en") or "").upper()
    return bool(g) and "FREE" not in g


def printed_en(e):
    """English name as printed: TFDA name, plus the strength when the name lacks one."""
    has = re.search(r"\d+(\.\d+)?\s*(MCG|MG|G|IU|%)", e["name_en"].upper())
    return e["name_en"] if has else f"{e['name_en']} {e['strength'].lower()}"


def is_capsule(e):
    # whole words only: brand names such as CAPAIN, CAPRELSA or CAPLETS are tablets
    return ("capsule" in (e["shape"] or "").lower() or "膠囊" in e["name_zh"]
            or bool(re.search(r"\bCAP(?:S|SULES?)?\b", e["name_en"].upper())))


def unit_en(e):
    return "capsule" if is_capsule(e) else "tablet"


def appearance_zh(e, sep="、", order=("color", "shape", "imprint")):
    parts = {"color": zh_words(e["color"], COLOR_ZH), "shape": zh_words(e["shape"], SHAPE_ZH), "imprint": e["imprint"]}
    return sep.join(parts[k] for k in order if parts[k])


def appearance_en(e, sep=", "):
    return sep.join(p for p in (e["color"], e["shape"], e["imprint"]) if p)


def generic(e):
    """Generic name for 學名 lines; blank when TFDA has none (never the brand name)."""
    return (e.get("ingredient_en") or "").upper()


# ---------------------------------------------------------------- drawing helpers
CLOSERS = set("）)」』、，。：；！？％%")


def wrap(d, text, f, max_w):
    """Greedy wrap: never cuts a word, never truncates, never starts a line with closing punctuation."""
    tokens = re.findall(r"\d[\d./]*\s(?:mg|MG|mcg|MCG|g|G|IU)\b|[A-Za-z0-9.,/%()\-\"“”'+:#*]+|\s+|.", text)
    lines, cur = [], ""
    for t in tokens:
        if d.textlength(cur + t, font=f) <= max_w or not cur.strip() or t[0] in CLOSERS:
            cur += t
        else:
            lines.append(cur.rstrip())
            cur = t.lstrip()
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


def text_block(d, xy, text, f, max_w, fill=INK, gap=8):
    x, y = xy
    for line in wrap(d, text, f, max_w):
        d.text((x, y), line, font=f, fill=fill)
        y += f.size + gap
    return y


def finish(d, W, H, label_id, footer_y=None):
    d.text((W - 30, 12), label_id, font=font(JH, 22), fill=GREY, anchor="ra")
    d.text((W / 2, footer_y or H - 40), MOCK, font=font(JH, 24), fill=RED, anchor="mm")


def barcode(d, x, y, w, h, rng):
    cx = x
    while cx < x + w:
        bw = rng.choice([2, 3, 5])
        if rng.random() < .55:
            d.rectangle([cx, y, cx + bw - 1, y + h], fill=INK)
        cx += bw


def qr(d, x, y, s, rng):
    n = 21
    c = s / n
    for i in range(n):
        for j in range(n):
            if rng.random() < .45:
                d.rectangle([x + i * c, y + j * c, x + (i + 1) * c, y + (j + 1) * c], fill=INK)
    for fx, fy in ((0, 0), (n - 7, 0), (0, n - 7)):
        d.rectangle([x + fx * c, y + fy * c, x + (fx + 7) * c, y + (fy + 7) * c], fill="white", outline=INK, width=int(c))
        d.rectangle([x + (fx + 2) * c, y + (fy + 2) * c, x + (fx + 5) * c, y + (fy + 5) * c], fill=INK)


def tractor_holes(d, w, h, color, step=78, r=13):
    for y in range(60, h - 30, step):
        for x in (28, w - 28):
            d.ellipse([x - r, y - r, x + r, y + r], outline=color, width=3)


def checkbox(d, x, y, ticked, s=30):
    d.rectangle([x, y, x + s, y + s], outline=INK, width=3)
    if ticked:
        d.line([x + 4, y + s * .5, x + s * .4, y + s - 4, x + s + 4, y - 6], fill=INK, width=4)


def icon(d, kind, x, y, s, c):
    """Simple line pictograms drawn here (no third-party artwork)."""
    w = max(3, int(s / 25))
    if kind == "morning":  # rising sun over a horizon
        d.line([x, y + s * .75, x + s, y + s * .75], fill=c, width=w)
        d.pieslice([x + s * .2, y + s * .35, x + s * .8, y + s * 1.15], 180, 360, outline=c, width=w)
        for i in range(5):
            ax = x + s * (.1 + .2 * i)
            d.line([ax, y + s * .28, ax, y + s * .08], fill=c, width=w)
    elif kind == "noon":  # full sun
        cx, cy, r = x + s / 2, y + s / 2, s * .2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=w)
        for i in range(8):
            a = i * math.pi / 4
            d.line([cx + math.cos(a) * r * 1.5, cy + math.sin(a) * r * 1.5,
                    cx + math.cos(a) * r * 2.2, cy + math.sin(a) * r * 2.2], fill=c, width=w)
    elif kind == "evening":  # crescent moon + star
        d.ellipse([x + s * .15, y + s * .15, x + s * .75, y + s * .85], fill=c)
        d.ellipse([x + s * .32, y + s * .08, x + s * .92, y + s * .72], fill="white")
        d.text((x + s * .72, y + s * .55), "*", font=font(MING, int(s * .4)), fill=c)
    elif kind == "bedtime":  # bed + zZ
        d.rectangle([x + s * .05, y + s * .55, x + s * .95, y + s * .72], outline=c, width=w)
        d.line([x + s * .05, y + s * .3, x + s * .05, y + s * .9], fill=c, width=w)
        d.ellipse([x + s * .12, y + s * .4, x + s * .3, y + s * .55], outline=c, width=max(2, w - 1))
        d.text((x + s * .5, y), "zZ", font=font(MING, int(s * .35)), fill=c)
    elif kind in ("before", "after"):  # bowl: full with chopsticks = before, empty = after
        d.chord([x + s * .1, y + s * .25, x + s * .9, y + s * .95], 0, 180, outline=c, width=w)
        if kind == "before":
            d.chord([x + s * .18, y + s * .3, x + s * .82, y + s * .8], 180, 360, outline=c, width=max(2, w - 1))
            d.line([x + s * .7, y + s * .05, x + s * .95, y + s * .55], fill=c, width=max(2, w - 1))
            d.line([x + s * .8, y + s * .05, x + s * 1.0, y + s * .5], fill=c, width=max(2, w - 1))


def pill_photo(d, box, color, shape):
    x0, y0, x1, y1 = box
    d.rectangle(box, fill=(35, 45, 90))
    rgb = RGB.get((color or "white").split("/")[0].split()[0].lower(), (235, 235, 230))
    cx, cy, w, h = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) * .5, (y1 - y0) * .45
    if (shape or "").lower() == "capsule":
        d.rounded_rectangle([cx - w / 2, cy - h / 3, cx + w / 2, cy + h / 3], radius=h / 3, fill=rgb, outline="white")
    elif (shape or "").lower() in ("oval", "oblong", "rectangle"):
        d.ellipse([cx - w / 2, cy - h / 3, cx + w / 2, cy + h / 3], fill=rgb, outline="white")
    else:
        d.ellipse([cx - h / 2, cy - h / 2, cx + h / 2, cy + h / 2], fill=rgb, outline="white")


def ticked(dr, key, style):
    return style != "text" and (key in (dr["gt_slots"] or []) or key == dr["meal"])


# ---------------------------------------------------------------- F1: VGH bilingual (W1)
F1_NOTES = ["1. 本藥品請依醫師指示服用，勿自行增減劑量或停藥。",
            "2. 服藥期間如出現皮疹、呼吸困難等過敏症狀，應立即停藥並就醫。",
            "3. 可能副作用及發生率請參閱藥品仿單（副作用是否發生因人而異）。",
            "＊本單未載全部資訊，若仍有用藥疑問，請諮詢醫藥人員＊"]


def render_f1(e, dr, rng, label_id):
    """Portrait, like W1: black bilingual field labels in a green box, long 用藥需知 block, 3-line red footer."""
    W, H = 1400, 1880
    G = (40, 130, 80)
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    d.ellipse([150, 25, 255, 130], outline=G, width=5)
    d.text((W / 2 + 40, 68), "臺 北 榮 民 總 醫 院", font=font(KAI, 66), fill=G, anchor="mm")
    d.text((W / 2 + 40, 135), "Taipei Veterans General Hospital", font=font(JHB, 40), fill=G, anchor="mm")
    barcode(d, 120, 170, 330, 60, rng); barcode(d, W - 450, 170, 330, 60, rng)  # same rng use as before
    d.text((285, 236), "11512110325", font=font(MING, 24), fill=INK, anchor="ma")
    d.text((W - 285, 236), "4700000000000", font=font(MING, 24), fill=INK, anchor="ma")
    val, small = font(MING, 32), font(JH, 20)
    d.text((80, 282), "領 藥 號：  V-0325        健保", font=val, fill=INK); d.text((80, 318), "Prescription No.", font=small, fill=INK)
    d.text((900, 282), "藥袋數：   01 - 01", font=val, fill=INK); d.text((900, 318), "Bag No.", font=small, fill=INK)
    L, R, vx = 60, W - 60, 320
    vw = R - vx - 30
    unit = unit_en(e)
    top = y = 350

    def label(yy, zh, en):
        d.text((80, yy), f"{zh}：", font=val, fill=INK)
        if en:
            d.text((80, yy + 38), en, font=small, fill=INK)

    def rule(yy):
        d.line([L, yy, R, yy], fill=G, width=3)

    # 姓名
    label(y + 12, "姓    名", "Patient Name")
    for x, v, en in ((vx, "王ＯＯ", ""), (vx + 230, "Ｏ", "Sex"), (vx + 380, "ＯＯ 歲", "Age"), (vx + 590, "病歷號：ＸＸＸＸＸＸ-Ｘ", "History No.")):
        d.text((x, y + 14), v, font=val, fill=INK)
        if en:
            d.text((x, y + 52), en, font=small, fill=INK)
    y += 90; rule(y)
    # 用法用量: Chinese first, then English with its own Administration / Dosage labels (as on W1)
    label(y + 12, "用法用量", "")
    d.text((vx, y + 12), "口服", font=val, fill=INK)
    d.text((vx, y + 54), zh_timing(dr), font=val, fill=INK)
    d.text((vx + 620, y + 54), zh_dose(dr), font=val, fill=INK)
    d.text((80, y + 104), "Administration", font=small, fill=INK); d.text((vx, y + 98), "Oral", font=val, fill=INK)
    yy = text_block(d, (vx, y + 140), en_timing(dr), val, vw)
    d.text((80, yy + 6), "Dosage", font=small, fill=INK); d.text((vx, yy), en_dose(dr, unit), font=val, fill=INK)
    y = yy + 56; rule(y)
    # 藥名
    label(y + 12, "藥    名", "Drug Name")
    d.text((vx, y + 12), e["name_zh"], font=val, fill=INK)
    y = max(y + 100, text_block(d, (vx, y + 54), printed_en(e), val, vw) + 10); rule(y)
    # 外觀標記 + 廠牌 share one section on W1
    label(y + 12, "外觀標記", "Appearance")
    d.text((vx, y + 12), appearance_zh(e), font=val, fill=INK)
    d.text((vx, y + 52), appearance_en(e), font=font(MING, 28), fill=INK)
    label(y + 100, "廠    牌", "Manufacturer")
    d.text((vx, y + 100), "範例藥廠", font=val, fill=INK)
    d.text((vx + 380, y + 100), f"發藥量：  {quantity(dr, 28)}  粒  {unit}(s)", font=val, fill=INK)
    d.text((vx + 380, y + 138), "Quantity", font=small, fill=INK)
    y += 180; rule(y)
    # 臨床用途
    label(y + 12, "臨床用途", "Clinical Uses")
    d.text((vx, y + 12), "依醫師指示", font=val, fill=INK)
    d.text((vx, y + 52), "As directed by the physician", font=font(MING, 28), fill=INK)
    y += 100; rule(y)
    # 用藥需知 (long instruction block, as on W1)
    label(y + 12, "用藥需知", "Other Instructions")
    yy = y + 12
    for t in F1_NOTES:
        yy = text_block(d, (vx, yy), t, val, vw, gap=10)
    y = yy + 14; rule(y)
    # 處方醫師 block: two columns of bilingual labels
    for i, (l1, e1, v1, l2, e2, v2) in enumerate((
            ("處方醫師", "Physician", "ＯＯＯ醫師", "處方天數", "Duration", "28   day(s)"),
            ("就診科別", "Division", "ＯＯ科", "調劑藥師", "Pharmacist-1", "ＯＯＯ"),
            ("日期時間", "Date & Time", "115/12/11", "核對藥師", "Pharmacist-2", "ＯＯＯ"))):
        yy = y + 12 + i * 78
        label(yy, l1, e1); d.text((vx, yy), v1, font=val, fill=INK)
        d.text((720, yy), f"{l2}：", font=val, fill=INK); d.text((720, yy + 38), e2, font=small, fill=INK)
        d.text((930, yy), v2, font=val, fill=INK)
    y += 12 + 3 * 78
    d.rectangle([L, top, R, y], outline=G, width=4)
    d.text((80, y + 20), "請當面點清及核對藥品才離開藥局；並注意效期，未標示者為一個月", font=font(JH, 30), fill=RED)
    d.text((80, y + 62), "Please verify your medications and amounts before leaving the pharmacy.", font=font(JH, 26), fill=RED)
    d.text((80, y + 98), "The expiration date is one month unless labeled on the package.", font=font(JH, 26), fill=RED)
    assert y + 140 < H - 60, f"F1 content overflows the footer ({y + 140} >= {H - 60})"
    finish(d, W, H, label_id)
    return img


# ---------------------------------------------------------------- F2: TFDA rounded box (W2)
def render_f2(e, dr, rng, label_id):
    W, H = 1754, 1240
    G, NAVY = (100, 150, 30), (20, 30, 110)
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    for y in range(80, H - 60, 75):
        for x in (40, W - 40):
            d.ellipse([x - 16, y - 16, x + 16, y + 16], fill=NAVY)
    d.rectangle([75, 30, W - 75, H - 30], outline=INK, width=2)
    d.text((W / 2, 90), "OOXX附設醫院", font=font(JHB, 46), fill=G, anchor="mm")
    d.text((W / 2, 145), "ＯＯ市ＯＯ區ＯＯ街ＯＯ號", font=font(JHB, 30), fill=G, anchor="mm")
    lab, val, valb = font(JHB, 34), font(JH, 34), font(JHB, 40)
    d.text((140, 210), "日期：", font=lab, fill=G); d.text((250, 210), "115年12月11日", font=valb, fill=INK)
    d.text((1300, 205), "領藥號：", font=lab, fill=G); d.text((1460, 200), "520", font=valb, fill=INK)
    d.rounded_rectangle([130, 270, W - 130, H - 140], radius=50, outline=G, width=4)
    d.text((170, 300), "病歷號：", font=lab, fill=G); d.text((320, 296), "x9x9", font=valb, fill=INK)
    d.text((560, 300), "姓名：", font=lab, fill=G); d.text((670, 296), "xxx", font=valb, fill=INK)
    d.text((900, 300), "性別：", font=lab, fill=G); d.text((1010, 300), "Ｏ", font=val, fill=INK)
    d.text((1200, 300), "年齡：", font=lab, fill=G); d.text((1310, 300), "x歲", font=val, fill=INK)
    d.line([130, 360, W - 130, 360], fill=G, width=3)
    d.text((170, 380), "用法/用量：", font=lab, fill=G)
    d.text((240, 440), f"口服 {zh_timing(dr)} {zh_dose(dr)}", font=val, fill=INK)
    d.text((1250, 380), "給藥天數：", font=lab, fill=G); d.text((1320, 440), "7天", font=valb, fill=INK)
    d.line([130, 500, W - 130, 500], fill=G, width=3)
    d.text((170, 520), "藥　名：", font=lab, fill=G)
    y = text_block(d, (240, 575), printed_en(e), valb, 900)
    d.text((240, y), e["name_zh"], font=val, fill=INK)
    d.text((1120, 520), "用途：", font=lab, fill=G); d.text((1180, 580), "依醫師指示", font=val, fill=INK)
    d.text((170, y + 60), "藥物外觀描述：", font=lab, fill=G)
    d.text((240, y + 115), appearance_zh(e, " ", ("shape", "color", "imprint")), font=val, fill=INK)
    d.text((170, y + 180), "特殊注意事項：(副作用)", font=lab, fill=G)
    d.text((240, y + 235), "請依照醫師、藥師指示服用", font=val, fill=INK)
    d.text((1120, y + 180), "效期與貯存條件：", font=lab, fill=G)
    d.text((1140, y + 235), "領藥後六個月/常溫貯存", font=val, fill=INK)
    d.line([130, H - 230, W - 130, H - 230], fill=G, width=3)
    d.text((170, H - 205), "處方醫師：王OO醫師     調劑藥師：黃OO藥師     覆核藥師：陳OO藥師", font=lab, fill=G)
    d.text((W / 2, H - 95), "請核對藥袋姓名，當面點清藥品數量及種類    藥物諮詢專線：23456789", font=lab, fill=G, anchor="mm")
    finish(d, W, H, label_id, footer_y=H - 55)
    return img


# ---------------------------------------------------------------- F3: hospital continuous form (W3)
def render_f3(e, dr, rng, label_id):
    W, H = 1754, 1800
    P = (150, 60, 120)
    img = Image.new("RGB", (W, H), (252, 250, 250)); d = ImageDraw.Draw(img)
    tractor_holes(d, W, H, (170, 170, 170), step=100, r=16)
    lab, en, val = font(JHB, 30), font(JH, 20), font(MING, 38)
    d.text((W / 2, 70), "平  安  醫  院", font=font(KAI, 60), fill=INK, anchor="mm")
    d.text((110, 140), "地址：ＯＯ市ＯＯ路ＯＯ號", font=lab, fill=P)
    for i, t in enumerate(("電        話：(  )", "掛號預約專線：(  )", "用藥諮詢專線：(  )")):
        d.text((1180, 100 + i * 38), t, font=lab, fill=P)
    d.line([100, 215, W - 100, 215], fill=P, width=2)

    def field(x, y, zh, eng, value=""):
        d.text((x, y), zh, font=lab, fill=P); d.text((x, y + 36), eng, font=en, fill=P)
        if value:
            d.text((x + 190, y - 4), value, font=val, fill=INK)
    field(110, 235, "調劑日期：", "Dispense Date", "115/12/11"); field(720, 235, "領藥序號：", ""); field(1250, 235, "藥袋數：", "")
    d.line([100, 310, W - 100, 310], fill=P, width=2)
    field(110, 330, "病歷號碼：", "Chart No."); field(720, 330, "處方醫師：", "Doctor"); field(1250, 330, "科別：", "Department")
    field(110, 420, "姓名：", "Name", "王ＯＯ"); field(720, 420, "性別：", "Sex(M.F)", "Ｏ"); field(1250, 420, "年齡：", "Age", "ＯＯ")
    d.text((130, 540), "藥品名稱／含量", font=lab, fill=P); d.text((130, 576), "Brand Name/Contains", font=en, fill=P)
    for x, zh, eng in ((1180, "單位", "Unit"), (1360, "數量", "Quantity"), (1540, "天份", "Day")):
        d.text((x, 540), zh, font=lab, fill=P); d.text((x, 576), eng, font=en, fill=P)
    d.line([100, 615, W - 100, 615], fill=P, width=2)
    text_block(d, (140, 640), f"{e['name_en']}（{e['name_zh']}  範例藥廠）", val, 1000)
    d.text((1180, 640), e["strength"].lower(), font=val, fill=INK)
    d.text((1360, 640), f"{quantity(dr, 28)}粒", font=val, fill=INK)
    d.text((1540, 640), "28天", font=val, fill=INK)
    d.line([100, 790, W - 100, 790], fill=P, width=2)
    y = 830
    admin = f"口服 {zh_timing(dr, short=True)}{'' if dr['kind'] == 'prn' else '服用'} {zh_dose(dr)}"
    for zh, eng, value in (("用法與用量", "Administration", admin),
                           ("主要適應症", "Indications", "依醫師指示"), ("主要副作用", "Major Side Effects", "請依醫師指示"),
                           ("其他用藥指示", "Other Instructions", "整粒服用。保存於涼處")):
        d.text((130, y), zh, font=lab, fill=P); d.text((130, y + 36), eng, font=en, fill=P)
        d.text((420, y), value, font=val, fill=INK)
        y += 110
    # On W3 one rounded box holds the drug table and the four instruction rows
    d.rounded_rectangle([100, 520, W - 100, y - 20], radius=30, outline=P, width=3)
    d.rectangle([130, y + 10, 800, y + 260], outline=P, width=2)
    notes = ["注意事項", "1. 請核對姓名，保留藥袋至藥品用完。", "2. 請當面點清藥品種類及數量。", "3. 藥品請存放陰涼處。",
             "4. 請依照醫師指示用藥，切勿過量。", "5. 請放置於兒童不易取得之處。"]
    for i, t in enumerate(notes):
        d.text((150, y + 25 + i * 38), t, font=font(JH, 24), fill=P)
    d.text((150, y + 300), "覆核藥師", font=lab, fill=P); d.text((150, y + 336), "Recheck", font=en, fill=P)
    d.text((900, y + 300), "調劑藥師", font=lab, fill=P); d.text((900, y + 336), "Pharmacist", font=en, fill=P)
    d.text((1100, y + 296), "ＯＯＯ藥師", font=val, fill=INK)
    d.text((W / 2, y + 395), "※其他藥物資訊請參考衛生福利部食品藥物管理署藥物品項查詢網站", font=font(JH, 22), fill=INK, anchor="mm")
    d.text((W / 2, y + 425), "網址：ＯＯＯＯＯＯＯＯ", font=font(JH, 22), fill=INK, anchor="mm")
    finish(d, W, H, label_id)
    return img


# ---------------------------------------------------------------- F4: clinic table, several drugs (W4)
def f4_usage(e, dr):
    color = zh_words(e["color"], COLOR_ZH).replace("色", "")
    if dr["kind"] in ("explicit", "half", "no_meal"):
        t = f"{'、'.join(SLOT_SHORT[s] for s in dr['slots'])} {MEAL_ZH[dr['meal']]}".strip()
    else:
        t = zh_timing(dr)
    return f"{color}：{t}" if color else t


def f4_dose(e, dr):
    u = "cap" if is_capsule(e) else "tab"
    return f"0.5/{u}" if dr["half"] else f"{dr['k']}/{u}"


F4_INTERNAL = [("白包", "一日4次，需間隔4-6小時"), ("", "一日3次，需間隔4-6小時"), ("", "每天3次，每6～8小時"),
               ("", "一日2次，早晚間隔12小時"), ("", "一日1次"), ("", "藥水　每日　次，每次　c.c"),
               ("", "退燒藥水　每次　c.c"), ("紅包", "")]
F4_EXTERNAL = ["退燒栓劑", "止咳栓劑", "止吐栓劑", "外用藥膏　每日2～3次", "耳藥水", "鼻噴劑　每日　次"]


def f4_panel(d, bx, y0, x1, F):
    """Right-hand clinic panel of W4: printed frequency checkboxes, all left unticked (not instructions)."""
    d.text(((bx + x1) / 2, y0 + 60), "耳鼻喉科診所", font=F(44, True), fill=INK, anchor="mm")
    d.text((x1 - 70, y0 + 105), "女士", font=F(26), fill=INK); d.text((x1 - 70, y0 + 140), "先生", font=F(26), fill=INK)
    y = y0 + 190

    def block(title, items, y):
        top = y
        for i, ch in enumerate(title):
            d.text((bx + 22, y + 10 + i * 56), ch, font=F(44, True), fill=INK)
        for prefix, text in items:
            x = bx + 100
            if prefix:
                d.text((x, y), prefix, font=F(24), fill=INK)
            checkbox(d, x + 56, y + 3, False, s=24)
            d.text((x + 90, y), text, font=F(24), fill=INK)
            y += 44
        return max(y, top + 10 + len(title) * 56) + 16

    y = block("內服藥", F4_INTERNAL, y)
    d.text((bx + 100, y - 8), "需要時使用：體溫38.5°C以上", font=F(22), fill=INK)
    d.text((bx + 100, y + 24), "（肛溫38°C以上）", font=F(22), fill=INK)
    y += 72
    d.line([bx, y, x1, y], fill=INK, width=2)
    y = block("外用藥", [("", t) for t in F4_EXTERNAL], y + 20)
    d.text((bx + 40, y + 10), "年　　月　　日　　　日份", font=F(26), fill=INK)
    d.text((bx + 40, y + 60), "地址：ＯＯ區ＯＯ街ＯＯ號", font=F(26), fill=INK)
    d.text((bx + 40, y + 105), "電話：(0Ｏ) ＯＯＯＯ-ＯＯＯＯ", font=F(26), fill=INK)
    bottom = y + 160
    d.rectangle([bx, y0, x1, bottom], outline=INK, width=3)
    return bottom


def render_f4(rows, label_id):
    """W4 clinic layout: drug table with 4 sub-rows per drug + checkbox panel. Height grows with the drug count."""
    W = 1754
    F = lambda s, b=False: font(JHB if b else JH, s)
    img = Image.new("RGB", (W, 2500), "white"); d = ImageDraw.Draw(img)
    d.text((60, 60), "姓名：王ＯＯ    性別：Ｏ    調劑日期：115/12/11    調劑人員：林ＯＯ", font=F(30), fill=INK)
    x0, y0, cols = 60, 120, [430, 300, 120, 100, 90]  # 用藥明細 用法 一次量 總量 日數
    xs = [x0]
    for c in cols:
        xs.append(xs[-1] + c)
    y = y0
    d.rectangle([x0, y, xs[-1], y + 62], outline=INK, width=2)
    for i, h in enumerate(["用藥明細", "用法", "一次量", "總量", "日數"]):
        d.text((xs[i] + 12, y + 14), h, font=F(30), fill=INK)
        d.line([xs[i], y, xs[i], y + 62], fill=INK, width=2)
    y += 62
    for n, (e, dr) in enumerate(rows, start=1):
        cells = [wrap(d, f"{n}.{printed_en(e)}", F(26), cols[0] - 20), wrap(d, f4_usage(e, dr), F(26), cols[1] - 20),
                 [f4_dose(e, dr)], [quantity(dr, 7)], ["7"]]
        rh = max(62, 26 + 36 * max(len(c) for c in cells))
        d.rectangle([x0, y, xs[-1], y + rh], outline=INK, width=2)
        for i in range(1, 5):
            d.line([xs[i], y, xs[i], y + rh], fill=INK, width=2)
        for i, lines in enumerate(cells):
            for j, line in enumerate(lines):
                d.text((xs[i] + 10, y + 14 + j * 36), line, font=F(26), fill=INK)
        y += rh
        # W4 prints four sub-rows under each drug
        for t in ("適應症：依醫師指示", f"成份：{generic(e) or '—'}", "副作用：請依醫師指示", "警語：無特別指示"):
            sub = wrap(d, t, F(24), xs[-1] - x0 - 24)
            sh = max(50, 16 + 34 * len(sub))
            d.rectangle([x0, y, xs[-1], y + sh], outline=INK, width=2)
            for j, line in enumerate(sub):
                d.text((x0 + 12, y + 10 + j * 34), line, font=F(24), fill=INK)
            y += sh
    d.text(((x0 + xs[-1]) / 2, y + 36), f"共計 {len(rows)} 項", font=F(28), fill=INK, anchor="mm")
    for i, t in enumerate(("1.注意打 v 藥物會嗜睡，病中請依指示多休息", "2.地址：ＯＯ區ＯＯ街ＯＯ號　電話：0Ｏ-ＯＯＯＯＯＯ",
                           "3.其他藥物資訊請參考衛生福利部食品藥物管理署藥物品項查詢網站")):
        d.text((x0, y + 80 + i * 40), t, font=F(24), fill=INK)
    table_end = y + 80 + 3 * 40
    panel_end = f4_panel(d, xs[-1] + 40, y0, W - 60, F)
    H = max(table_end, panel_end) + 110
    img = img.crop((0, 0, W, H)); d = ImageDraw.Draw(img)
    finish(d, W, H, label_id)
    return img


# ---------------------------------------------------------------- F5: hospital bag with pictogram row (W5)
F5_CELLS = [("早上", "Pagi", "Morning", "Buổi sáng", "morning"), ("中午", "Siang", "Noon", "Buổi trưa", "noon"),
            ("晚上", "Malam", "Evening", "Buổi tối", "evening"), ("睡前", "Sebelum tidur", "Bedtime", "Trước khi ngủ", "bedtime"),
            ("飯前", "Sebelum makan", "Before meals", "Trước bữa ăn", "before"),
            ("飯後", "Sesudah makan", "After meals", "Sau bữa ăn", "after")]


def render_f5(e, dr, rng, label_id, style):
    """W5 layout. style: 'both' (text + ticks), 'symbols' (ticks only; text gives the dose only), 'text' (no ticks).
    As on W5, variable data is printed in colour (blue; drug name and total in red). Needs a drug with a generic name."""
    W, H = 1400, 1640
    T, BLUE = (20, 110, 70), (30, 60, 170)
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    lab, small = font(MING, 32), font(MING, 28)

    def field(x, y, label, value, color=INK, f=lab, width=None):
        """Label in black, value after it (wrapped with a hanging indent); returns the next y."""
        d.text((x, y), label, font=f, fill=INK)
        vx = x + d.textlength(label, font=f)
        return text_block(d, (vx, y), value, f, (width or W - 80 - vx), fill=color, gap=10)

    def rule(y):
        d.line([60, y, W - 60, y], fill=T, width=2)
    # header
    d.ellipse([330, 40, 420, 130], outline=T, width=4)
    d.text((440, 40), "東元醫療社團法人", font=font(JH, 20), fill=T)
    d.text((440, 62), "東元綜合醫院", font=font(JHB, 46), fill=T)
    d.text((440, 116), "TON-YEN GENERAL HOSPITAL", font=font(JHB, 20), fill=T)
    d.text((1010, 60), "領藥號碼", font=font(JH, 26), fill=INK); d.rectangle([1130, 48, 1330, 100], outline=INK, width=2)
    d.text((1150, 56), "P 0712", font=font(MING, 34), fill=INK)
    d.text((1010, 115), "藥袋數", font=font(JH, 26), fill=INK); d.text((1150, 112), "1 / 1", font=font(MING, 30), fill=INK)
    qr(d, 1190, 160, 120, rng)
    y = 180
    field(80, y, "姓    名：", "王ＯＯ", BLUE, width=400); field(560, y, "年齡：", "ＯＯ歲Ｏ個月", width=400)
    field(80, y + 46, "病 歷 號：", "ＯＯＯＯＯＯＯＯ", width=400); field(560, y + 46, "性別：", "Ｏ", width=300)
    rule(y + 100)
    y += 116
    dose = "0.5" if dr["half"] else str(dr["k"])
    if style == "symbols":
        line2 = f"每次 {dose} 顆"
    else:
        if dr["kind"] in ("explicit", "half", "no_meal"):
            each = "、".join(SLOT_SHORT[s] for s in dr["slots"])
            freq = f"每日{N_ZH[len(dr['slots'])]}次({each}各一次)" if len(dr["slots"]) > 1 else f"每日一次({each})"
        else:
            freq = zh_timing(dr)
        line2 = f"{freq}，每次 {dose} 顆"
    meal_word = MEAL_ZH[dr["meal"]]
    # meal goes on line 1 (as on the real bag) unless line 2 already says it, or the style is symbols-only
    line1 = "(內服藥) 口服" + ("" if style == "symbols" or (meal_word and meal_word in line2) else meal_word)
    d.text((80, y), f"用    法：{line1}", font=lab, fill=INK)
    d.text((240, y + 46), line2, font=lab, fill=INK)
    d.text((1070, y + 46), "天數：共 14 日份", font=small, fill=INK)
    y += 104
    # name block, as on W5: 學名 = code + generic name + strength (red), 中文名 and 商品名 (brand) in blue
    u = "CAP" if is_capsule(e) else "TAB"
    top, nw = y, 760
    d.text((80, y), "學    名：", font=lab, fill=INK)
    x = 80 + d.textlength("學    名：", font=lab)
    d.text((x, y), "C11 ", font=lab, fill=BLUE)
    y = text_block(d, (x + d.textlength("C11 ", font=lab), y), f"{generic(e).title()} {e['strength'].lower()}/{u}",
                   lab, nw - (x - 80) - 60, fill=RED, gap=10)
    y = field(80, y, "中 文 名：", e["name_zh"], BLUE, width=nw - 160)
    y = field(80, y, "商 品 名：", f"{printed_en(e)}/{u}", BLUE, width=nw - 160)
    y = field(80, y, "總    量：", f"{quantity(dr, 14)} 顆", RED, width=nw - 160)
    pill_photo(d, (900, top + 10, 1300, top + 230), e["color"], e["shape"])
    y = max(y, top + 240) + 6
    rule(y)
    y += 16
    y = field(80, y, "外    觀：", appearance_zh(e)) + 4
    y = field(80, y, "適 應 症：", "依醫師指示") + 4
    y = field(80, y, "副 作 用：", "副作用是否發生因人而異，若發生困擾的副作用，請盡速諮詢醫師或回診。") + 4
    y = field(80, y, "警    語：", "服藥期間請避免飲酒；如有嗜睡情形，請小心開車或操作機械。") + 4
    y = field(80, y, "注    意：", "（請預防跌倒）【數量請當場確認清楚】") + 4
    y = field(80, y, "預約回診：", "115/12/25(Ｏ) ＯＯ科 ＯＯ診ＯＯ號") + 4
    y = field(80, y, "藥品異動：", "115/12/01起更換廠商") + 6
    rule(y)
    y += 16
    for c1, c2, c3 in ((("科    別：", "ＯＯ科"), ("處方醫師：", "ＯＯＯ"), ("處方時間：", "115/12/11 14:30:05")),
                       (("調劑藥師：", "ＯＯＯ"), ("核對藥師：", "ＯＯＯ"), ("發藥藥師：", ""))):
        for x, (l, v) in zip((80, 520, 900), (c1, c2, c3)):
            field(x, y, l, v, f=small, width=380)
        y += 46
    y += 14
    # pictogram row: info QR | 6 cells (tick box, icon, Chinese + Indonesian, English + Vietnamese) | QR
    ch, side = 220, 120
    d.rectangle([60, y, 60 + side, y + ch], outline=T, width=2)
    d.text((60 + side / 2, y + 22), "藥品資訊", font=font(JH, 20), fill=INK, anchor="mm")
    qr(d, 75, y + 60, side - 30, rng)
    cx0, cw = 60 + side + 10, (W - 60 - side - 10 - 60 - side - 10) / 6
    for i, (zh, idn, eng, vn, key) in enumerate(F5_CELLS):
        x = cx0 + i * cw
        d.rectangle([x, y, x + cw, y + ch], outline=T, width=2)
        checkbox(d, x + 8, y + 8, ticked(dr, key, style), s=30)
        icon(d, key, x + cw / 2 - 38, y + 42, 76, T)
        d.text((x + 8, y + ch - 82), zh, font=font(JH, 22), fill=INK)
        d.text((x + cw - 8, y + ch - 78), eng, font=font("segoeui.ttf", 16), fill=INK, anchor="ra")
        d.text((x + cw / 2, y + ch - 42), idn, font=font("segoeui.ttf", 15), fill=INK, anchor="mm")
        d.text((x + cw / 2, y + ch - 20), vn, font=font("segoeui.ttf", 15), fill=INK, anchor="mm")
    qr(d, W - 60 - side + 15, y + 60, side - 30, rng)
    y += ch + 30
    d.text((W / 2, y), "請核對姓名、當面清點藥品種類及數量，並保留藥袋至藥品使用完畢。", font=font(JH, 24), fill=RED, anchor="mm")
    d.text((W / 2, y + 36), "【本藥品使用完畢，請送至各藥局回收站處理。】", font=font(JH, 24), fill=RED, anchor="mm")
    assert y + 60 < H - 70, f"F5 content overflows the footer ({y + 60} >= {H - 70})"
    finish(d, W, H, label_id)
    return img


# ---------------------------------------------------------------- F6: hospital outpatient bag (W6)
def render_f6(e, dr, rng, label_id):
    W, H = 1754, 1320
    G = (40, 150, 110)
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    val, lab = font(MING, 36), font(MING, 34)
    d.text((80, 20), "<門診診間>", font=font(MING, 24), fill=INK); d.text((80, 50), "115/12/11\n10:18:45", font=font(MING, 24), fill=INK)
    d.ellipse([330, 30, 450, 150], outline=G, width=5)
    d.text((W / 2 + 60, 60), "天 主 教 耕 莘 醫 院", font=font(KAI, 56), fill=G, anchor="mm")
    d.text((W / 2 + 60, 120), "Cardinal Tien Hospital", font=font(JH, 32), fill=G, anchor="mm")
    d.text((80, 175), "院址：ＯＯ市ＯＯ區ＯＯ路ＯＯ號", font=font(MING, 28), fill=G)
    d.text((1000, 165), "語音掛號專線：(0Ｏ)ＯＯＯＯＯＯＯＯ", font=font(MING, 26), fill=G)
    d.text((1000, 200), "藥物諮詢專線：(0Ｏ)ＯＯＯＯＯＯＯＯ", font=font(MING, 26), fill=G)
    d.rounded_rectangle([80, 250, W - 80, H - 150], radius=20, outline=G, width=4)
    d.text((110, 275), "病歷", font=lab, fill=G); d.rectangle([200, 270, 480, 320], fill="white", outline=INK, width=1)
    d.text((560, 275), "領藥號：", font=lab, fill=G); d.text((720, 265), "QM-0365(0)", font=font(MING, 48), fill=INK)
    d.text((1200, 275), "藥袋數：    1/1", font=lab, fill=G)
    d.line([80, 340, W - 80, 340], fill=G, width=3)
    d.text((110, 360), "姓名", font=lab, fill=G); d.rectangle([200, 355, 480, 405], fill="white", outline=INK, width=1)
    d.text((720, 360), "性別：Ｏ  ＯＯ歲", font=lab, fill=G); d.text((1150, 360), "調劑日期：115/12/11", font=lab, fill=G)
    d.line([80, 425, W - 80, 425], fill=G, width=3)
    y = text_block(d, (110, 445), f"藥  名：{printed_en(e)}  {e['name_zh']}", val, W - 260)
    y = text_block(d, (110, y + 10), f"學  名：{generic(e)}", val, W - 260)
    y += 25
    d.line([80, y, W - 80, y], fill=G, width=3)
    y += 20
    d.text((110, y), "途徑：口服", font=val, fill=INK); d.text((700, y), "By Mouth", font=val, fill=INK)
    if dr["kind"] in ("explicit", "half", "no_meal"):
        names = SLOT_SHORT if dr["meal"] else SLOT_FULL
        when = f"每天{N_ZH[len(dr['slots'])]}次；" + "、".join(names[s] for s in dr["slots"]) + MEAL_ZH[dr["meal"]]
    else:
        when = zh_timing(dr)
    d.text((110, y + 45), f"用法：{when}", font=val, fill=INK)
    d.text((210, y + 95), f"每次 {'半' if dr['half'] else dr['k']}顆            共{quantity(dr, 7)}顆", font=val, fill=INK)
    d.text((1300, y + 95), "天數：7", font=val, fill=INK)
    freq_en = {1: "once", 2: "twice", 3: "three times", 4: "four times"}[len(dr["slots"])]
    admin = "as needed" if dr["kind"] == "prn" else f"{freq_en} daily" + (f" {MEAL_EN[dr['meal']].replace('meals', 'meal')}" if dr["meal"] else "")
    u = "CAP" if is_capsule(e) else "TAB"
    each = f"1/2 {u}" if dr["half"] else f"{dr['k']} {u}"
    y = text_block(d, (110, y + 160), f"Administration: {each} each dose, {admin}", val, W - 260)
    d.line([80, y + 20, W - 80, y + 20], fill=G, width=3)
    y += 45
    d.text((160, y), "適應症：依醫師指示", font=val, fill=INK)
    d.text((160, y + 50), "副作用：請依醫師指示", font=val, fill=INK)
    text_block(d, (160, y + 100), f"注意事項：1.外觀：{appearance_zh(e, '，')}", val, W - 340)
    d.text((110, H - 210), "醫師：ＯＯＯ          調劑藥師：              核對藥師：ＯＯＯ", font=lab, fill=G)
    d.text((80, H - 130), "其他注意事項：1.請核對藥袋姓名，當面點清藥品數量及種類。", font=font(MING, 28), fill=RED)
    finish(d, W, H, label_id)
    return img


# ---------------------------------------------------------------- F7: clinic checkbox bag (W7)
def f7_line(dr, style):
    dose = "半" if dr["half"] else str(dr["k"])
    tail = f"每次 {dose} 粒"
    if style == "symbols":
        return tail
    if dr["kind"] in ("explicit", "half", "no_meal"):
        s = dr["slots"]
        text = f"每天{'、'.join(SLOT_SHORT[x] for x in s)}各一次" if len(s) > 1 else f"每天{SLOT_FULL[s[0]]}一次"
        text += f" {MEAL_ZH[dr['meal']]}" if dr["meal"] else ""
    else:
        text = zh_timing(dr)
    return f"{text}     {tail}"


def render_f7(e, dr, rng, label_id, style):
    """W7 clinic bag: tractor holes, ruled header rows, pictogram row, instruction rows and a bottom section."""
    W, H = 1240, 1980
    G = (46, 125, 80)
    LAB, VAL = (lambda s: font(KAI, s)), (lambda s: font(MING, s))
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    for yy in range(70, H - 40, 80):  # punched tractor holes on both edges (W7 is continuous-form paper)
        for xx in (26, W - 26):
            d.ellipse([xx - 12, yy - 12, xx + 12, yy + 12], fill=(185, 185, 185))
    d.ellipse([110, 45, 200, 135], outline=G, width=5)
    d.text((240, 90), "安馨民雄診所", font=LAB(64), fill=G, anchor="lm")
    d.text((W - 80, 98), "0Ｏ-ＯＯＯＯＯＯＯ 轉 ＯＯＯＯ", font=VAL(24), fill=G, anchor="rm")
    d.text((180, 190), "看診日期：  115 / 12 / 11", font=LAB(40), fill=INK)
    box_bottom = H - 110
    d.rounded_rectangle([60, 250, W - 60, box_bottom], radius=60, outline=G, width=5)

    def pair(x, y, label, value):
        d.text((x, y), label, font=LAB(44), fill=INK)
        d.text((x + d.textlength(label, font=LAB(44)) + 16, y + 2), value, font=VAL(40), fill=INK)

    def rule(y):
        d.line([60, y, W - 60, y], fill=G, width=3)
    y = 280
    pair(90, y, "姓名：", "王ＯＯ"); pair(560, y, "性別：", "Ｏ"); pair(900, y, "年齡：", "ＯＯ")
    y += 75; rule(y - 8)
    pair(90, y, "處方醫師：", "ＯＯＯ"); pair(620, y, "調劑藥師：", "ＯＯＯ")
    y += 75; rule(y - 8)
    pair(90, y, "天數：", "7"); pair(410, y, "發劑量：", f"{quantity(dr, 7)} 粒"); pair(820, y, "藥袋數：", "1/1袋")
    y += 75; rule(y - 8)
    d.text((90, y + 6), "藥品名稱：", font=LAB(44), fill=INK)
    y = text_block(d, (320, y + 10), printed_en(e), VAL(40), W - 100 - 320) + 10
    rule(y)
    y += 14
    for x, t, on in ((110, "口服藥", True), (480, "外用藥", False), (860, "注射藥", False)):
        d.text((x, y), t, font=LAB(44), fill=INK); checkbox(d, x + 140, y + 6, on, s=36)
    y += 70; rule(y)
    y += 24
    d.text((90, y), "中文名稱：", font=LAB(44), fill=INK)
    y = text_block(d, (320, y + 4), e["name_zh"], VAL(40), W - 100 - 320) + 20
    d.text((90, y), "適應症：", font=LAB(44), fill=INK); d.text((320, y + 4), "依醫師指示", font=VAL(40), fill=INK)
    y += 75
    d.text((90, y), "藥廠：", font=LAB(44), fill=INK); d.text((320, y + 4), "範例藥廠股份有限公司", font=VAL(40), fill=INK)
    y += 85
    d.text((90, y), "服用方法：", font=LAB(44), fill=INK)
    cells = [("早上", "morning"), ("中午", "noon"), ("晚上", "evening"), ("睡前", "bedtime"), ("飯前", "before"), ("飯後", "after")]
    cx0, cw, ch = 290, 142, 170
    for i, (zh, key) in enumerate(cells):
        x = cx0 + i * cw
        d.rectangle([x, y, x + cw, y + ch], outline=G, width=3)
        d.text((x + 10, y + 8), zh, font=LAB(32), fill=INK)
        checkbox(d, x + 95, y + 8, ticked(dr, key, style), s=34)
        icon(d, key, x + 25, y + 60, 90, G)
    y += ch + 45
    d.text((160, y), f7_line(dr, style), font=VAL(44), fill=INK)
    y += 85
    vx, vw = 320, W - 100 - 320
    d.text((90, y), "外觀形狀：", font=LAB(44), fill=INK)
    y = text_block(d, (vx, y + 4), appearance_zh(e, "/"), VAL(40), vw) + 14
    d.text((90, y), "用藥須知：", font=LAB(44), fill=INK)
    y = text_block(d, (vx, y + 4), "若發生皮疹、呼吸困難等過敏症狀，應立即停藥並就醫。", VAL(40), vw) + 14
    d.text((90, y), "副作用：", font=LAB(44), fill=INK)
    y = text_block(d, (vx, y + 4), "副作用因人而異，如有不適請洽醫師或藥師。", VAL(40), vw) + 14
    rule(y)
    y += 16
    for label, value in (("注意事項：", ""), ("警　　語：", ""), ("藥品儲存：", "室溫乾燥陰暗處"), ("有效期限：", "未標示者為二個月")):
        d.text((90, y), label, font=LAB(40), fill=INK)
        if value:
            d.text((vx + 40, y + 4), value, font=VAL(38), fill=INK)
        y += 56
    assert y < box_bottom - 10, f"F7 content overflows the box ({y} >= {box_bottom - 10})"
    finish(d, W, H, label_id, footer_y=H - 55)
    return img


# ---------------------------------------------------------------- generator run
import argparse
import csv

ALL_SLOTS = {"morning", "noon", "evening", "bedtime"}
RENDER = {"F1": render_f1, "F2": render_f2, "F3": render_f3, "F5": render_f5, "F6": render_f6, "F7": render_f7}
FORMATS = ("F1", "F2", "F3", "F4", "F5", "F6", "F7")
PORTRAIT_FORMATS = ("F5", "F7")  # formats with a time_style (pictogram row)
# Formats printed one label per A4 page (tall layouts); the others go two per page.
ONE_PER_PAGE = ("F1", "F3", "F4", "F5", "F7")
GROUP_FORMATS = ["F1", "F2", "F3", "F5", "F6", "F7"]
GT_COLS = ["label_id", "drug_no", "name_zh", "name_en", "pills_per_dose",
           "slots", "meal", "format", "direction_type", "time_style"]


def pick_drug(rng, candidates, kind, used_permits):
    """Pick an unused drug by permit; half doses only go to tablets (capsules are not split)."""
    avail = [e for e in candidates
             if e["permit"] not in used_permits and not (kind == "half" and is_capsule(e))]
    if not avail:
        raise RuntimeError(f"No available drugs left for kind={kind}")
    e = rng.choice(avail)
    used_permits.add(e["permit"])
    return e


def assign_time_styles(kinds):
    """Assign time_style for F5/F7 so symbols-only never pairs with unprinted slots."""
    n = len(kinds)
    if n == 12:
        printed_q = ["symbols"] * 4 + ["both"] * 3 + ["text"] * 2
        unprinted_q = ["both", "text", "text"]
    else:
        n_p = sum(1 for k in kinds if k in SLOTS_PRINTED)
        n_u = n - n_p
        printed_q = (["symbols", "both", "text"] * ((n_p // 3) + 1))[:n_p]
        unprinted_q = (["both", "text", "text"] * ((n_u // 3) + 1))[:n_u]
    return [printed_q.pop(0) if k in SLOTS_PRINTED else unprinted_q.pop(0) for k in kinds]


def gt_row(label_id, drug_no, e, dr, fmt, style, with_zh=True):
    return {
        "label_id": label_id,
        "drug_no": str(drug_no),
        "name_zh": e["name_zh"] if with_zh else "",
        "name_en": printed_en(e),
        "pills_per_dose": "" if dr["gt_pills"] is None else str(dr["gt_pills"]),
        "slots": ";".join(dr["gt_slots"]) if dr["gt_slots"] else "",
        "meal": dr["gt_meal"] or "",
        "format": fmt,
        "direction_type": dr["kind"],
        "time_style": style,
    }


def paste_fit(page, img, box):
    """Scale img proportionally to fit inside box and paste it centered."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    scale = min(bw / img.width, bh / img.height)
    nw, nh = int(round(img.width * scale)), int(round(img.height * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    page.paste(resized, (x0 + (bw - nw) // 2, y0 + (bh - nh) // 2))


def build_pdf(label_images, out_pdf):
    """Build print_A4.pdf at 150 dpi (1240 x 1754 px per page)."""
    A4 = (1240, 1754)
    pages = []
    cur_page = None
    slot_idx = 0
    landscape_boxes = [(40, 32, 1200, 862), (40, 892, 1200, 1722)]
    portrait_box = (40, 47, 1200, 1707)

    for fmt, img in label_images:
        if fmt in ONE_PER_PAGE:
            if cur_page is not None:
                pages.append(cur_page)
                cur_page = None
                slot_idx = 0
            page = Image.new("RGB", A4, "white")
            paste_fit(page, img, portrait_box)
            pages.append(page)
        else:
            if cur_page is None:
                cur_page = Image.new("RGB", A4, "white")
                slot_idx = 0
            paste_fit(cur_page, img, landscape_boxes[slot_idx])
            slot_idx += 1
            if slot_idx == 2:
                pages.append(cur_page)
                cur_page = None
                slot_idx = 0

    if cur_page is not None:
        pages.append(cur_page)

    pages[0].save(out_pdf, save_all=True, append_images=pages[1:], resolution=150.0)
    return len(pages)


def resolve_exp_path(p_str: str, exp_dir: Path) -> Path:
    """Resolve CLI path relative to experiments/ (or repo root if prefixed with experiments/)."""
    p = Path(p_str)
    if p.is_absolute():
        return p
    return (exp_dir.parent / p) if (p.parts and p.parts[0] == "experiments") else (exp_dir / p)


def main():
    exp_dir = Path(__file__).resolve().parents[1]
    root_dir = exp_dir.parent
    cfg = json.loads((exp_dir / "config.json").read_text(encoding="utf-8"))

    parser = argparse.ArgumentParser(description="Generate synthetic medicine-bag test labels.")
    parser.add_argument("--seed", type=int, default=cfg["seed"])
    parser.add_argument("--per-format", type=int, default=cfg["labels_per_format"])
    parser.add_argument("--out-dir", type=str, default=None, help="Output folder (default: data/mock_labels)")
    parser.add_argument("--exclude-gt", type=str, default=None, help="Ground-truth CSV whose name_en drugs are excluded")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    per_fmt = args.per_format
    n_groups = cfg["n_groups"]

    tfda_path = root_dir / "Sam_Function1_LINE_Bot" / "f1_prepare" / "data" / "tfda_lookup.json"
    out_dir = resolve_exp_path(args.out_dir, exp_dir) if args.out_dir else (exp_dir / "data" / "mock_labels")
    out_dir.mkdir(parents=True, exist_ok=True)

    pool = load_pool(tfda_path)
    gpool = [e for e in pool if has_generic(e)]
    used_permits = set()
    if args.exclude_gt:
        excl_path = resolve_exp_path(args.exclude_gt, exp_dir)
        with excl_path.open("r", encoding="utf-8", newline="") as f:
            excluded_names = {r["name_en"] for r in csv.DictReader(f) if r.get("name_en")}
        for e in pool:
            if printed_en(e) in excluded_names or e["name_en"] in excluded_names:
                used_permits.add(e["permit"])

    quota_keys = list(KIND_QUOTA_12.keys())
    quota_weights = list(KIND_QUOTA_12.values())

    label_images = []
    gt_rows = []

    for fmt in FORMATS:
        if fmt == "F4":
            for i in range(1, per_fmt + 1):
                label_id = f"{fmt}_{i:02d}"
                # Redraw whole label until printed slots cover all 4 times of day
                while True:
                    n_drugs = rng.choice([3, 4, 5])
                    kinds = rng.choices(quota_keys, weights=quota_weights, k=n_drugs)
                    drs = [make_direction(rng, k) for k in kinds]
                    covered = {s for dr in drs if dr["kind"] in SLOTS_PRINTED for s in dr["gt_slots"]}
                    if covered == ALL_SLOTS:
                        break
                rows = []
                for drug_no, dr in enumerate(drs, start=1):
                    e = pick_drug(rng, gpool, dr["kind"], used_permits)
                    rows.append((e, dr))
                    gt_rows.append(gt_row(label_id, drug_no, e, dr, fmt, "", with_zh=False))
                img = render_f4(rows, label_id)
                img.save(out_dir / f"{label_id}.png")
                label_images.append((fmt, img))
        else:
            kinds = kind_schedule(per_fmt, rng)
            styles = assign_time_styles(kinds) if fmt in PORTRAIT_FORMATS else [""] * per_fmt
            src_pool = gpool if fmt in ("F5", "F6") else pool  # F5 and F6 print a generic name (學名)
            for i, (kind, style) in enumerate(zip(kinds, styles), start=1):
                label_id = f"{fmt}_{i:02d}"
                e = pick_drug(rng, src_pool, kind, used_permits)
                dr = make_direction(rng, kind)
                call_args = (e, dr, rng, label_id) + ((style,) if fmt in PORTRAIT_FORMATS else ())
                img = RENDER[fmt](*call_args)
                img.save(out_dir / f"{label_id}.png")
                label_images.append((fmt, img))
                gt_rows.append(gt_row(label_id, 1, e, dr, fmt, style, with_zh=True))

    n_pages = build_pdf(label_images, out_dir / "print_A4.pdf")

    with (out_dir / "mock_ground_truth.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=GT_COLS)
        writer.writeheader()
        writer.writerows(gt_rows)

    next_idx = {fmt: 1 for fmt in GROUP_FORMATS}
    group_rows = []
    for g in range(1, n_groups + 1):
        size = 3 if g % 2 == 1 else 4
        fmts = rng.sample(GROUP_FORMATS, size)
        ids = []
        for fmt in fmts:
            ids.append(f"{fmt}_{next_idx[fmt]:02d}")
            next_idx[fmt] += 1
        group_rows.append({"group_id": f"G{g:02d}", "label_ids": ";".join(ids), "condition": "clear"})

    with (out_dir / "groups.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["group_id", "label_ids", "condition"])
        writer.writeheader()
        writer.writerows(group_rows)

    print(f"Generated {len(label_images)} PNGs, {n_pages} PDF pages, {len(gt_rows)} GT rows, {len(group_rows)} groups.")


if __name__ == "__main__":
    main()

