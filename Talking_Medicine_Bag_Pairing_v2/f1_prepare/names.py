"""Drug-name normalisation shared by build_tfda_lookup.py and tfda.py.

Both sides must normalise the same way, or exact matches silently stop working.
"""

import re
import unicodedata

_UNITS = {"MG": "MG", "毫克": "MG", "公絲": "MG", "MCG": "MCG", "微克": "MCG", "G": "G", "公克": "G", "IU": "IU", "%": "%"}
_STRENGTH = re.compile(r"(\d+(?:\.\d+)?)\s*(MCG|MG|毫克|公絲|微克|公克|IU|%|G(?![A-Z]))")
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_QUOTED = re.compile(r"[\"“”〝〞「」『』][^\"“”〝〞「」『』]*[\"“”〝〞「」『』]")
_FORM_EN = re.compile(
    r"\b(FILM[- ]?COATED|F\.?\s?C\.?|SUGAR[- ]?COATED|S\.?C\.?|ENTERIC[- ]?COATED|E\.?C\.?|COATED|ENTERIC|"
    r"TABLETS?|TABS?\.?|CAPSULES?|CAPS?\.?|PILLS?|HARD|SOFT|ORALLY DISINTEGRATING|CHEWABLE|"
    r"DISPERSIBLE|EFFERVESCENT|MICROENCAPSULATED|E\.?M\.?C\.?)\b"  # EMC = enteric microcapsule
)
_FORM_ZH = re.compile(r"(持續性藥效|長效|緩釋|口溶|口崩|咀嚼|發泡|腸溶微粒|腸溶|膜衣|糖衣|軟|硬)?(錠|膠囊|丸|片)")


def _clean(text: str) -> str:
    return unicodedata.normalize("NFKC", text).upper()


def strength(text: str) -> str | None:
    """Canonical strength like "5MG" or "5MG/160MG"; None when none is printed."""
    found = [f"{float(n):g}{_UNITS[u]}" for n, u in _STRENGTH.findall(_clean(text))]
    return "/".join(dict.fromkeys(found)) or None


def normalize(text: str) -> str:
    """Name without strength, dosage form, maker tags in quotes, brackets or punctuation."""
    t = _clean(text)
    t = _QUOTED.sub(" ", t)
    t = _BRACKETS.sub(" ", t)
    t = _STRENGTH.sub(" ", t)
    t = _FORM_EN.sub(" ", t)
    t = _FORM_ZH.sub(" ", t)
    t = re.sub(r"[^\w一-鿿]+", " ", t)
    return " ".join(w for w in t.split() if not w.isdigit())  # bare numbers are leftover strengths


_SALTS = {"SODIUM", "POTASSIUM", "CALCIUM", "MAGNESIUM", "HCL", "HYDROCHLORIDE", "HYDROBROMIDE", "BESYLATE",
          "BESILATE", "MESYLATE", "MALEATE", "FUMARATE", "SUCCINATE", "TARTRATE", "CITRATE", "SULFATE", "SULPHATE",
          "ACETATE", "PHOSPHATE", "MONOHYDRATE", "DIHYDRATE", "TRIHYDRATE", "ANHYDROUS"}


def without_salts(norm: str) -> str:
    """ "DICLOFENAC SODIUM" -> "DICLOFENAC": the ingredient, whatever salt the maker uses."""
    return " ".join(w for w in norm.split() if w not in _SALTS)


def ingredient(text: str) -> str | None:
    """The ingredient a TFDA name gives in brackets, e.g. "VOREN ... (DICLOFENAC)" -> "DICLOFENAC"."""
    inside = re.findall(r"\(([^)]*)\)", _clean(text))
    if not inside:
        return None
    return without_salts(normalize(inside[-1])) or None


def is_chinese(text: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in text)
