"""Shared paths, environment setup, and Wilson confidence interval helper."""
import json
import math
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "LINE-Yao"  # the app (formerly Sam_Function1_LINE_Bot, same f1_prepare reading logic)
SAM = APP  # old name, kept so the frozen scripts import it unchanged
DATA = ROOT / "experiments" / "data"


def setup():
    """Add LINE-Yao to sys.path, load its .env, and return config.json."""
    app_str = str(APP)
    if app_str not in sys.path:
        sys.path.insert(0, app_str)
    load_dotenv(APP / ".env")
    cfg_path = ROOT / "experiments" / "config.json"
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def wilson(k, n):
    """Return (pct, low, high) in [0, 100] for a 95% Wilson interval (z = 1.96)."""
    if n == 0:
        return (math.nan, math.nan, math.nan)
    z = 1.96
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return (p * 100.0, max(0.0, center - half) * 100.0, min(1.0, center + half) * 100.0)
