"""Unit tests for experiments/run_eval.py transient error detection (Fix 1)."""
import sys
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = EXP_DIR / "src"
SAM_DIR = EXP_DIR.parent / "Sam_Function1_LINE_Bot"
for p in (SRC_DIR, SAM_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from f1_prepare.vlm import VLMError
from run_eval import is_transient


def test_is_transient_network_message():
    assert is_transient(VLMError("gemini-3.5-flash-lite: network error or timeout")) is True


def test_is_transient_403_message():
    assert is_transient(VLMError("gemini-3.5-flash-lite: access denied or model unavailable (HTTP 403)")) is True


def test_is_transient_unusable_answer_is_false():
    assert is_transient(VLMError("gemini-x gave no usable answer")) is False


def test_is_transient_timeout_error():
    assert is_transient(TimeoutError()) is True
