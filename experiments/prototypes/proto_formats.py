"""Prototypes of all seven label formats (F1-F7), sharing one drug pool, one set of direction
rules and one set of ground-truth rules (PLAN.md: only what is printed; lenient meal-anchored
slots; fractions -> blank pills). Layouts and institution names copy public sample bags; people,
addresses and phone numbers are masked; every label carries a red MOCK footer.

Usage: python proto_formats.py <tfda_lookup.json> <out_dir>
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
    return "capsule" in (e["shape"] or "").lower() or bool(re.search(r"\bCAP", e["name_en"].upper()))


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
def render_f1(e, dr, rng, label_id):
    W, H = 1754, 1430
    G = (40, 130, 80)
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    d.text((W / 2, 70), "臺 北 榮 民 總 醫 院", font=font(KAI, 72), fill=G, anchor="mm")
    d.text((W / 2, 140), "Taipei Veterans General Hospital", font=font(JHB, 44), fill=G, anchor="mm")
    barcode(d, 120, 170, 330, 60, rng); barcode(d, W - 450, 170, 330, 60, rng)
    d.text((80, 260), "領 藥 號：  V-0325        健保", font=font(MING, 36), fill=INK)
    d.text((1150, 260), "藥袋數：   01 - 01", font=font(MING, 36), fill=INK)
    top = 320
    rows = [("姓    名", "Patient Name", 90), ("用法用量", "Administration / Dosage", 230), ("藥    名", "Drug Name", 150),
            ("外觀標記", "Appearance", 90), ("廠    牌", "Manufacturer", 95), ("臨床用途", "Clinical Uses", 90),
            ("處方醫師", "Physician", 150)]
    y = top
    val, small = font(MING, 34), font(JH, 22)
    unit = unit_en(e)
    d.rectangle([70, top, W - 70, top + sum(r[2] for r in rows)], outline=G, width=4)
    for zh, en, h in rows:
        d.line([70, y, W - 70, y], fill=G, width=3)
        d.text((90, y + 12), f"{zh}：", font=val, fill=G)
        d.text((90, y + 54), en, font=small, fill=G)
        vx, vw = 400, W - 500
        if zh.startswith("姓"):
            d.text((vx, y + 20), "王ＯＯ      Ｏ   Ｏ     ＯＯ 歲      病歷號：ＸＸＸＸＸＸＸ-Ｘ", font=val, fill=INK)
        elif zh.startswith("用法"):
            d.text((vx, y + 12), "口服", font=val, fill=INK)
            d.text((vx, y + 56), zh_timing(dr), font=val, fill=INK)
            d.text((vx + 800, y + 56), zh_dose(dr), font=val, fill=INK)
            d.text((vx, y + 110), "Oral", font=val, fill=INK)
            text_block(d, (vx, y + 150), f"{en_timing(dr)}    {en_dose(dr, unit)}", val, vw)
        elif zh.startswith("藥"):
            d.text((vx, y + 12), e["name_zh"], font=val, fill=INK)
            text_block(d, (vx, y + 62), printed_en(e), val, vw)
        elif zh.startswith("外觀"):
            d.text((vx, y + 10), appearance_zh(e), font=val, fill=INK)
            d.text((vx, y + 50), appearance_en(e), font=font(MING, 28), fill=INK)
        elif zh.startswith("廠"):
            d.text((vx, y + 16), f"範例藥廠            發藥量：  {quantity(dr, 28)}  粒 {unit}(s)", font=val, fill=INK)
        elif zh.startswith("臨床"):
            d.text((vx, y + 10), "依醫師指示", font=val, fill=INK)
            d.text((vx, y + 50), "As directed by the physician", font=font(MING, 28), fill=INK)
        else:
            d.text((vx, y + 12), "ＯＯＯ 醫師         處方天數 Duration：  28  day(s)", font=val, fill=INK)
            d.text((vx, y + 62), "調劑藥師：ＯＯＯ    核對藥師：ＯＯＯ    日期：115/12/11", font=val, fill=INK)
        y += h
    d.text((80, y + 25), "請當面點清及核對藥品才離開藥局；並注意效期，未標示者為一個月", font=font(JH, 30), fill=RED)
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
    W, H = 1754, 1720
    P = (150, 60, 120)
    img = Image.new("RGB", (W, H), (252, 250, 250)); d = ImageDraw.Draw(img)
    tractor_holes(d, W, H, (170, 170, 170), step=100, r=16)
    lab, en, val = font(JHB, 30), font(JH, 20), font(MING, 38)
    d.text((W / 2, 70), "平  安  醫  院", font=font(KAI, 60), fill=INK, anchor="mm")
    d.text((110, 140), "地址：ＯＯ市ＯＯ路ＯＯ號", font=lab, fill=P)
    d.text((1000, 125), "電    話：(  )", font=lab, fill=P); d.text((1000, 165), "掛號預約專線：(  )", font=lab, fill=P)
    d.line([100, 215, W - 100, 215], fill=P, width=2)

    def field(x, y, zh, eng, value=""):
        d.text((x, y), zh, font=lab, fill=P); d.text((x, y + 36), eng, font=en, fill=P)
        if value:
            d.text((x + 190, y - 4), value, font=val, fill=INK)
    field(110, 235, "調劑日期：", "Dispense Date", "115/12/11"); field(720, 235, "領藥序號：", ""); field(1250, 235, "藥袋數：", "")
    d.line([100, 310, W - 100, 310], fill=P, width=2)
    field(110, 330, "病歷號碼：", "Chart No."); field(720, 330, "處方醫師：", "Doctor"); field(1250, 330, "科別：", "Department")
    field(110, 420, "姓名：", "Name", "王ＯＯ"); field(720, 420, "性別：", "Sex(M.F)", "Ｏ"); field(1250, 420, "年齡：", "Age", "ＯＯ")
    d.rounded_rectangle([100, 520, W - 100, 790], radius=30, outline=P, width=3)
    d.text((130, 540), "藥品名稱／含量", font=lab, fill=P); d.text((130, 576), "Brand Name/Contains", font=en, fill=P)
    for x, zh, eng in ((1180, "單位", "Unit"), (1360, "數量", "Quantity"), (1540, "天份", "Day")):
        d.text((x, 540), zh, font=lab, fill=P); d.text((x, 576), eng, font=en, fill=P)
    d.line([100, 615, W - 100, 615], fill=P, width=2)
    text_block(d, (140, 640), f"{e['name_en']}（{e['name_zh']}  範例藥廠）", val, 1000)
    d.text((1180, 640), e["strength"].lower(), font=val, fill=INK)
    d.text((1360, 640), f"{quantity(dr, 28)}粒", font=val, fill=INK)
    d.text((1540, 640), "28天", font=val, fill=INK)
    y = 830
    admin = f"口服 {zh_timing(dr, short=True)}{'' if dr['kind'] == 'prn' else '服用'} {zh_dose(dr)}"
    for zh, eng, value in (("用法與用量", "Administration", admin),
                           ("主要適應症", "Indications", "依醫師指示"), ("主要副作用", "Major Side Effects", "請依醫師指示"),
                           ("其他用藥指示", "Other Instructions", "整粒服用。保存於涼處")):
        d.text((130, y), zh, font=lab, fill=P); d.text((130, y + 36), eng, font=en, fill=P)
        d.text((420, y), value, font=val, fill=INK)
        y += 110
    d.rectangle([130, y + 10, 800, y + 260], outline=P, width=2)
    notes = ["注意事項", "1. 請核對姓名，保留藥袋至藥品用完。", "2. 請當面點清藥品種類及數量。", "3. 藥品請存放陰涼處。",
             "4. 請依照醫師指示用藥，切勿過量。", "5. 請放置於兒童不易取得之處。"]
    for i, t in enumerate(notes):
        d.text((150, y + 25 + i * 38), t, font=font(JH, 24), fill=P)
    d.text((150, y + 300), "覆核藥師", font=lab, fill=P); d.text((150, y + 336), "Recheck", font=en, fill=P)
    d.text((900, y + 300), "調劑藥師", font=lab, fill=P); d.text((900, y + 336), "Pharmacist", font=en, fill=P)
    d.text((1100, y + 296), "ＯＯＯ藥師", font=val, fill=INK)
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


def render_f4(rows, label_id):
    W, H = 1754, 1240
    F = lambda s, b=False: font(JHB if b else JH, s)
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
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
        sub = wrap(d, f"成份：{generic(e) or '—'}　　外觀：{appearance_zh(e)}", F(24), xs[-1] - x0 - 24)
        sh = max(62, 26 + 34 * len(sub))
        d.rectangle([x0, y, xs[-1], y + sh], outline=INK, width=2)
        for j, line in enumerate(sub):
            d.text((x0 + 12, y + 16 + j * 34), line, font=F(24), fill=GREY)
        y += sh
    d.text((x0 + 600, y + 20), f"共計 {len(rows)} 項", font=F(28), fill=INK)
    bx = xs[-1] + 40
    d.rectangle([bx, y0, W - 60, y0 + 560], outline=INK, width=3)
    d.text(((bx + W - 60) / 2, y0 + 60), "耳鼻喉科診所", font=F(44, True), fill=INK, anchor="mm")
    d.text((bx + 20, y0 + 140), "內服藥　請按指示服用", font=F(28), fill=INK)
    d.text((bx + 20, y0 + 200), "地址：ＯＯ區ＯＯ街ＯＯ號", font=F(26), fill=INK)
    d.text((bx + 20, y0 + 250), "電話：(0Ｏ) ＯＯＯＯ-ＯＯＯＯ", font=F(26), fill=INK)
    finish(d, W, H, label_id)
    return img


# ---------------------------------------------------------------- F5: hospital bag with pictogram row (W5)
def render_f5(e, dr, rng, label_id, style):
    """style: 'both' (text + ticks), 'symbols' (ticks only; text gives the dose only), 'text' (no ticks)."""
    W, H = 1400, 1754
    T = (20, 100, 110)
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    lab = font(MING, 34)
    d.ellipse([360, 50, 440, 130], outline=T, width=4)
    d.text((460, 55), "東元綜合醫院", font=font(JHB, 44), fill=T)
    d.text((460, 108), "TON-YEN GENERAL HOSPITAL", font=font(JH, 24), fill=T)
    d.text((1050, 60), "領藥號碼", font=font(JH, 26), fill=INK); d.rectangle([1170, 50, 1340, 100], outline=INK, width=2)
    d.text((1190, 58), "P 0712", font=font(MING, 32), fill=INK)
    d.text((1050, 115), "藥袋數       1/1", font=font(JH, 26), fill=INK)
    qr(d, 1180, 160, 130, rng)
    y = 180
    d.text((80, y), "姓    名：王ＯＯ", font=lab, fill=INK); d.text((620, y), "年齡：ＯＯ歲", font=lab, fill=INK)
    d.text((80, y + 50), "病 歷 號：ＯＯＯＯＯＯＯＯ", font=lab, fill=INK); d.text((620, y + 50), "性別：Ｏ", font=lab, fill=INK)
    d.line([60, y + 110, W - 60, y + 110], fill=INK, width=2)
    y += 130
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
    d.text((240, y + 50), line2, font=lab, fill=INK)
    d.text((1050, y + 50), "天數：共 14 日份", font=font(MING, 30), fill=INK)
    y += 110
    d.text((80, y), "學    名：", font=lab, fill=INK)
    y2 = text_block(d, (80 + d.textlength("學    名：", font=lab), y), f"C11 {printed_en(e)}", lab, 620, gap=16)
    d.text((80, y2), f"中 文 名：{e['name_zh']}", font=lab, fill=INK)
    d.text((80, y2 + 50), f"總    量：{quantity(dr, 14)} 顆", font=lab, fill=INK)
    pill_photo(d, (900, y + 60, 1300, y + 280), e["color"], e["shape"])
    y += 300
    d.text((80, y), f"外    觀：{appearance_zh(e)}", font=lab, fill=INK)
    d.text((80, y + 60), "適 應 症：依醫師指示", font=lab, fill=INK)
    y = text_block(d, (80, y + 120), "副 作 用：副作用並非每位病人都會發生，若發生不適，請立即與醫師或藥師聯繫。", font(MING, 30), W - 160)
    y = text_block(d, (80, y + 10), "警    語：請依醫師指示服用，勿自行調整劑量。", font(MING, 30), W - 160)
    d.rectangle([80, y + 20, W - 80, y + 70], outline=RED, width=3)
    d.text((100, y + 28), "注    意：（請預防跌倒）", font=font(MING, 30), fill=INK)
    y += 110
    d.text((80, y), "醫    師：ＯＯＯ          調劑藥師：ＯＯＯ          核對藥師：ＯＯＯ", font=font(MING, 30), fill=INK)
    y += 70
    cells = [("早上", "Morning", "morning"), ("中午", "Noon", "noon"), ("晚上", "Evening", "evening"),
             ("睡前", "Bedtime", "bedtime"), ("飯前", "Before meals", "before"), ("飯後", "After meals", "after")]
    cw, ch = (W - 160) / 6, 210
    for i, (zh, eng, key) in enumerate(cells):
        x = 80 + i * cw
        d.rectangle([x, y, x + cw, y + ch], outline=T, width=3)
        checkbox(d, x + 10, y + 10, ticked(dr, key, style), s=34)
        icon(d, key, x + cw / 2 - 45, y + 50, 90, T)
        d.text((x + cw / 2, y + 160), zh, font=font(JH, 26), fill=INK, anchor="mm")
        d.text((x + cw / 2, y + 190), eng, font=font(JH, 18), fill=INK, anchor="mm")
    d.text((W / 2, y + ch + 50), "藥袋使用完畢請勿任意丟棄，以防個人資料外流", font=font(JH, 26), fill=RED, anchor="mm")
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
    W, H = 1240, 1754
    G = (46, 125, 80)
    LAB, VAL = (lambda s: font(KAI, s)), (lambda s: font(MING, s))
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    d.text((W / 2, 90), "安馨民雄診所", font=LAB(64), fill=G, anchor="mm")
    d.text((180, 190), "看診日期：  115 / 12 / 11", font=LAB(40), fill=INK)
    d.rounded_rectangle([60, 250, W - 60, 1640], radius=60, outline=G, width=5)

    def pair(x, y, label, value):
        d.text((x, y), label, font=LAB(44), fill=INK)
        d.text((x + d.textlength(label, font=LAB(44)) + 16, y + 2), value, font=VAL(40), fill=INK)
    y = 290
    pair(90, y, "姓名：", "王ＯＯ"); pair(560, y, "性別：", "Ｏ"); pair(900, y, "年齡：", "ＯＯ")
    y += 80
    pair(90, y, "處方醫師：", "ＯＯＯ"); pair(620, y, "調劑藥師：", "ＯＯＯ")
    y += 80
    pair(90, y, "天數：", "7"); pair(440, y, "發劑量：", f"{quantity(dr, 7)} 粒")
    y += 80
    d.line([60, y - 10, W - 60, y - 10], fill=G, width=3)
    d.text((90, y + 10), "藥品名稱：", font=LAB(44), fill=INK)
    y = text_block(d, (320, y + 14), printed_en(e), VAL(40), W - 100 - 320) + 20
    for x, t, on in ((110, "口服藥", True), (480, "外用藥", False), (860, "注射藥", False)):
        d.text((x, y), t, font=LAB(44), fill=INK); checkbox(d, x + 140, y + 6, on, s=36)
    y += 100
    d.text((90, y), "中文名稱：", font=LAB(44), fill=INK)
    y = text_block(d, (320, y + 4), e["name_zh"], VAL(40), W - 100 - 320) + 30
    d.text((90, y), "適應症：", font=LAB(44), fill=INK); d.text((320, y + 4), "依醫師指示", font=VAL(40), fill=INK)
    y += 80
    d.text((90, y), "藥廠：", font=LAB(44), fill=INK); d.text((320, y + 4), "範例藥廠股份有限公司", font=VAL(40), fill=INK)
    y += 100
    d.text((90, y), "服用方法：", font=LAB(44), fill=INK)
    cells = [("早上", "morning"), ("中午", "noon"), ("晚上", "evening"), ("睡前", "bedtime"), ("飯前", "before"), ("飯後", "after")]
    cx0, cw, ch = 290, 142, 170
    for i, (zh, key) in enumerate(cells):
        x = cx0 + i * cw
        d.rectangle([x, y, x + cw, y + ch], outline=G, width=3)
        d.text((x + 10, y + 8), zh, font=LAB(32), fill=INK)
        checkbox(d, x + 95, y + 8, ticked(dr, key, style), s=34)
        icon(d, key, x + 25, y + 60, 90, G)
    y += ch + 60
    d.text((160, y), f7_line(dr, style), font=VAL(44), fill=INK)
    y += 100
    d.text((90, y), "外觀形狀：", font=LAB(44), fill=INK)
    d.text((320, y + 4), appearance_en(e, "/"), font=VAL(40), fill=INK)
    y += 80
    d.text((90, y), "藥品儲存：", font=LAB(44), fill=INK); d.text((320, y + 4), "室溫乾燥陰暗處", font=VAL(40), fill=INK)
    finish(d, W, H, label_id, footer_y=1690)
    return img


# ---------------------------------------------------------------- prototype run
RENDER = {"F1": render_f1, "F2": render_f2, "F3": render_f3, "F5": render_f5, "F6": render_f6, "F7": render_f7}
STYLED = ("F5", "F7")
# Two samples per single-drug format, chosen to show different direction types and time styles.
SAMPLES = [("F1", "explicit", None), ("F1", "half", None), ("F2", "explicit", None), ("F2", "freq_only", None),
           ("F3", "three_meals", None), ("F3", "prn", None), ("F5", "explicit", "both"), ("F5", "no_meal", "symbols"),
           ("F6", "no_meal", None), ("F6", "explicit", None), ("F7", "explicit", "symbols"), ("F7", "three_meals", "both")]
# F4 rows: (slots, meal, kind); together each label covers morning, noon, evening and bedtime.
F4_PLANS = [
    [(["morning", "noon", "evening", "bedtime"], "after", "explicit"), (["morning"], "after", "half"), (["evening"], "after", "explicit")],
    [(["noon"], "before", "explicit"), (["morning", "evening"], "after", "freq_only"), (["bedtime"], None, "explicit"),
     (["morning", "noon", "evening"], "after", "half"), (["morning"], "after", "explicit")],
]


def pick(rng, pool, kind, taken=()):
    """Random drug for a direction type; half doses only go to tablets (capsules are not split)."""
    while True:
        e = rng.choice(pool)
        if e not in taken and not (kind == "half" and is_capsule(e)):
            return e


def truth_of(e, dr, with_zh=True):
    return dict(name_zh=e["name_zh"] if with_zh else "", name_en=printed_en(e),
                pills=dr["gt_pills"], slots=dr["gt_slots"], meal=dr["gt_meal"], kind=dr["kind"])


def main():
    pool = load_pool(sys.argv[1])
    gpool = [e for e in pool if has_generic(e)]
    print(f"pool {len(pool)} drugs; with generic name {len(gpool)}")
    out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(2026)
    n = Counter()
    for fmt, kind, style in SAMPLES:
        if style == "symbols":
            assert kind in SLOTS_PRINTED, "symbols-only needs printed times"
        n[fmt] += 1
        label_id = f"{fmt}_{n[fmt]}"
        e, dr = pick(rng, gpool if fmt == "F6" else pool, kind), make_direction(rng, kind)
        args = (e, dr, rng, label_id) + ((style,) if fmt in STYLED else ())
        RENDER[fmt](*args).save(out / f"{label_id}.png")
        truth = truth_of(e, dr)
        if style:
            truth["time_style"] = style
        print(label_id, json.dumps(truth, ensure_ascii=False))
    for i, plan in enumerate(F4_PLANS, start=1):
        rows = []
        for slots, meal, kind in plan:
            e = pick(rng, gpool, kind, [r[0] for r in rows])
            rows.append((e, make_direction(rng, kind, slots, meal)))
        render_f4(rows, f"F4_{i}").save(out / f"F4_{i}.png")
        print(f"F4_{i}", json.dumps([truth_of(e, dr, with_zh=False) for e, dr in rows], ensure_ascii=False))
    for size in (12, 10):
        print(f"quota check, {size} labels of one format:", dict(Counter(kind_schedule(size, random.Random(1)))))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
