"""Check extracted drug names against the TFDA lookup and fill appearance.

A miss is normal (the lookup does not cover every drug) and means "family checks
manually". An ambiguous name (several products fit) is treated like a miss.
"""

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from rapidfuzz import fuzz, process

from contract.schema import Drug
from f1_prepare.names import is_chinese, normalize, strength, without_salts

LOOKUP_PATH = Path(__file__).parent / "data" / "tfda_lookup.json"
THRESHOLD = 95  # conservative: a wrong match is worse than a miss (AMCOPINE vs AMOPINE scores 93)
MARGIN = 3  # another product this close to the best one makes the match ambiguous
TABLET_SHAPES = {"round", "oval", "rectangle", "triangle", "pentagon", "hexagon", "octagon", "teardrop", "circular", "oblong"}
SYNONYMS = {"circular": "round", "elliptical": "oval", "oblong": "oval", "grey": "gray",
            "transparent": "clear", "square": "rectangle", "beige": "brown"}


@dataclass
class Match:
    entry: dict | None
    reason: str | None = None  # why there is no entry


class TfdaLookup:
    def __init__(self, entries: list[dict]):
        self.entries = entries

    @classmethod
    def load(cls, path: Path = LOOKUP_PATH) -> "TfdaLookup":
        return cls(json.loads(path.read_text(encoding="utf-8")))

    @cached_property
    def _ingredients(self) -> dict[str, set[str]]:
        """Ingredient names other products list in brackets, per language."""
        return {lang: {e[f"ingredient_{lang}"] for e in self.entries if e[f"ingredient_{lang}"]} for lang in ("en", "zh")}

    def find(self, printed_name: str, shape: str | None = None, color: str | None = None) -> Match:
        """Try the English part of the printed name, then the Chinese part.

        `shape` and `color` are what the bag prints; they only tell look-alike products apart
        (same name and strength, e.g. a Voren capsule and a Voren tablet)."""
        form = _bag_form(printed_name, shape)
        en = re.sub(r"[\u4e00-\u9fff]+", " ", printed_name)
        zh = "".join(ch for ch in printed_name if is_chinese(ch) or ch.isdigit() or ch in "mgMG.")
        results = [self._find(part, chinese, form, color) for part, chinese in ((en, False), (zh, True)) if normalize(part)]
        for r in results:
            if r.entry or r.reason == "ambiguous":
                return r
        return Match(None, "not in TFDA lookup")

    def _find(self, name: str, chinese: bool, form: str | None, color: str | None) -> Match:
        key, st = normalize(name), strength(name)
        lang = "zh" if chinese else "en"
        field = f"name_{lang}_norm"
        pool = [e for e in self.entries if st is None or e["strength"] in (None, st)]
        base = without_salts(key)
        if base in self._ingredients[lang]:
            # A generic name ("Diclofenac sodium 50mg") fits every maker's product with that ingredient;
            # only the printed strength, form and colour may single one out.
            same = [e for e in pool if e[f"ingredient_{lang}"] == base or without_salts(e[field]) == base]
            return _pick(same, st, form, color)
        exact = [e for e in pool if e[field] == key]
        if exact:
            return _pick(exact, st, form, color)
        scorer = fuzz.ratio if chinese else fuzz.token_sort_ratio
        hits = process.extract(key, [e[field] for e in pool], scorer=scorer, score_cutoff=THRESHOLD, limit=None)
        if not hits:
            return Match(None, "not in TFDA lookup")
        best = hits[0][1]
        return _pick([pool[i] for _, score, i in hits if score >= best - MARGIN], st, form, color)


def _bag_form(name: str, shape: str | None) -> str | None:
    """"capsule" or "tablet" when the bag says so in the name or the printed shape."""
    n = unicodedata.normalize("NFKC", name).upper()
    if re.search(r"\bCAP(S|SULES?)?\b|膠囊", n) or (shape or "").lower() == "capsule":
        return "capsule"
    if re.search(r"\bTAB(S|LETS?)?\b|錠", n) or (shape or "").lower() in TABLET_SHAPES:
        return "tablet"
    return None


def _tfda_form(entry: dict) -> str | None:
    return None if not entry["shape"] else "capsule" if "capsule" in entry["shape"] else "tablet"


def _pick(candidates: list[dict], st: str | None, form: str | None, color: str | None) -> Match:
    """The one product, or narrow look-alikes using only what the bag prints: exact strength,
    then capsule vs tablet, then colour. A step that would leave nothing is skipped."""
    steps = [
        lambda e: st is not None and e["strength"] == st,
        lambda e: form is not None and _tfda_form(e) == form,
        lambda e: bool(_words(color) & _words(e["color"])),
    ]
    for keep in steps:
        if len({e["permit"] for e in candidates}) == 1:
            break
        candidates = [e for e in candidates if keep(e)] or candidates
    return Match(candidates[0]) if len({e["permit"] for e in candidates}) == 1 else Match(None, "ambiguous")


def _words(value: str | None) -> set[str]:
    """Colour or shape words, e.g. "red and transparent" -> {"red", "clear"}."""
    words = re.split(r"[/,+&\s]+", (value or "").lower())
    return {SYNONYMS.get(w, w) for w in words if w and w != "and"}


def verify(drug: Drug, lookup: TfdaLookup) -> list[str]:
    """Set TFDA fields on `drug` in place and return its flags.

    Appearance printed on the bag is never overwritten: TFDA only fills empty fields,
    and a disagreement becomes a flag for the family.
    """
    match = lookup.find(drug.name, drug.appearance.shape, drug.appearance.color)
    if match.entry is None:
        drug.verified = False
        if match.reason == "ambiguous":
            return [f"{drug.drug_id}: several TFDA products match this name, check manually"]
        return [f"{drug.drug_id}: name not in TFDA lookup"]

    e = match.entry
    drug.verified, drug.tfda_permit, drug.name_en = True, e["permit"], e["name_en"]
    flags = []
    app = drug.appearance
    for field in ("color", "shape"):
        printed, tfda = getattr(app, field), e[field]
        if printed is None:
            setattr(app, field, tfda)
        elif tfda and not _words(printed) & _words(tfda):
            flags.append(f"{drug.drug_id}: bag says {field} {printed}, TFDA says {tfda}")
    app.imprint = app.imprint or e["imprint"]
    app.image_urls = app.image_urls or e["image_urls"]
    return flags
