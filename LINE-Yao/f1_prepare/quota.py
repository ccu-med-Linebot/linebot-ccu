"""Living with Gemini free-tier limits.

Each model has its own free-tier quota (e.g. 20 requests/day for gemini-3.8-flash), so when one
model is used up we move to the next. `Cooldowns` remembers until when a model is used up, using
the retry delay Google sends back, and keeps it in LOCAL_DB so a server restart does not spend
requests rediscovering it. `ResultCache` answers a re-upload of the same photo from memory.
"""

import hashlib
import json
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MINUTE, BUSY, DAY = 60.0, 300.0, 24 * 3600.0


def _error_details(response_json) -> list[dict]:
    return ((response_json or {}).get("error") or {}).get("details") or []


def retry_delay(response_json) -> float | None:
    """Seconds Google asks us to wait (RetryInfo.retryDelay, e.g. "79086s"), if it says."""
    for d in _error_details(response_json):
        if d.get("@type", "").endswith("RetryInfo") and (m := re.fullmatch(r"([\d.]+)s", d.get("retryDelay", ""))):
            return float(m.group(1))
    return None


def is_daily(response_json) -> bool:
    return any("PerDay" in v.get("quotaId", "")
               for d in _error_details(response_json) for v in d.get("violations", []))


def cooldown_for(code: int | None, response_json) -> float:
    """How long to leave a model alone after this error."""
    if code == 429:
        return retry_delay(response_json) or (DAY if is_daily(response_json) else MINUTE)
    if code and code >= 500:
        return BUSY  # "high demand" tends to last a while; don't make every upload wait on it
    return DAY  # 400/404: this model can't do the request (wrong name, unsupported option)


def human(seconds: float) -> str:
    s = int(seconds + 0.999)
    if s < 90:
        return f"{s} s"
    if s < 3600:
        return f"{round(s / 60)} min"
    return f"{s // 3600} h {s % 3600 // 60} min"


class Cooldowns:
    def __init__(self, path: Path):
        self.path, self.lock = path, threading.Lock()
        try:
            self.until: dict[str, float] = json.loads(path.read_text())
        except (OSError, ValueError):
            self.until = {}

    def remaining(self, model: str) -> float:
        return max(0.0, self.until.get(model, 0.0) - time.time())

    def block(self, model: str, seconds: float) -> None:
        with self.lock:
            self.until[model] = time.time() + seconds
            self.until = {m: t for m, t in self.until.items() if t > time.time()}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.until, indent=1))


_cooldowns: dict[Path, Cooldowns] = {}


def cooldowns() -> Cooldowns:
    path = Path(os.environ.get("LOCAL_DB", ROOT / ".localdb")) / "gemini_cooldowns.json"
    if path not in _cooldowns:
        _cooldowns[path] = Cooldowns(path)
    return _cooldowns[path]


class ResultCache:
    """Extraction results by photo hash, in memory only (never on disk), for a few hours."""

    def __init__(self, size: int = 32, ttl: float = 6 * 3600):
        self.size, self.ttl, self.lock = size, ttl, threading.Lock()
        self.items: OrderedDict[str, tuple[float, list]] = OrderedDict()

    def get(self, image: bytes) -> list | None:
        key = hashlib.sha256(image).hexdigest()
        with self.lock:
            hit = self.items.get(key)
            if not hit or time.time() - hit[0] > self.ttl:
                return None
            self.items.move_to_end(key)
            return [d.model_copy(deep=True) for d in hit[1]]

    def put(self, image: bytes, drugs: list) -> None:
        with self.lock:
            self.items[hashlib.sha256(image).hexdigest()] = (time.time(), [d.model_copy(deep=True) for d in drugs])
            while len(self.items) > self.size:
                self.items.popitem(last=False)
