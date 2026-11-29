"""C6 Output Checker (CP-5): decides whether an explanation may be shown.

Every number must come from the authoritative Runway Result (read from the store, not from
what C5 passed along), and the text must be plain, short, and free of purchasing advice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .engine import TIER_LABEL

BANNED = re.compile(
    r"\b(order\w*|buy\w*|purchas\w*|guarantee\w*|certain\w*|definite\w*|should|must|"
    r"recommend\w*|suggest\w*|advise\w*)\b", re.I)
MARKUP = re.compile(r"[<>{}`\[\]]|https?://|www\.|\]\(")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
NUM_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?")


@dataclass
class CheckOutcome:
    ok: bool
    failures: list[str] = field(default_factory=list)


def allowed_numbers(result: dict) -> list[float]:
    keys = ("on_hand", "expected_total", "high_total", "runway_expected", "runway_high",
            "shortfall_expected", "shortfall_high", "days_to_delivery")
    return [float(result[k]) for k in keys]


def _number_ok(n: float, allowed: list[float]) -> bool:
    return any(abs(round(v, k) - n) < 1e-9 for v in allowed for k in (0, 1, 2))


def check_explanation(text: str, result: dict, ingredient_name: str, delivery_date: str,
                      max_chars: int = 600) -> CheckOutcome:
    failures: list[str] = []
    if not text or not text.strip():
        return CheckOutcome(False, ["EMPTY"])
    if len(text) > max_chars:
        failures.append("TOO_LONG")
    if MARKUP.search(text):
        failures.append("MARKUP")
    if BANNED.search(text):
        failures.append("BANNED_LANGUAGE")
    if ingredient_name.lower() not in text.lower():
        failures.append("NAME_MISSING")
    if TIER_LABEL[result["tier"]].lower() not in text.lower():
        failures.append("TIER_MISSING")
    if any(d != delivery_date for d in DATE_RE.findall(text)):
        failures.append("DATE_MISMATCH")
    if delivery_date not in text:
        failures.append("DATE_MISSING")

    bare = re.sub(re.escape(ingredient_name), " ", text, flags=re.I)
    bare = DATE_RE.sub(" ", bare)
    allowed = allowed_numbers(result)
    bad = [n for n in NUM_RE.findall(bare) if not _number_ok(float(n), allowed)]
    if bad:
        failures.append("NUMBER_MISMATCH:" + ",".join(bad))
    return CheckOutcome(not failures, failures)
