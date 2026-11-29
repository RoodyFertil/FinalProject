"""C1 Intake & Validation (CP-1): reject impossible input, normalise units, stamp provenance."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta

from .units import UnitError, convert, normalize_unit

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-]{0,39}$")
MAX_NAME_WORDS = 4
# Defence in depth only. The real protections are: approved-field whitelist, no AI tools, the checker.
SUSPICIOUS_NAME_WORDS = {"ignore", "disregard", "instruction", "instructions", "previous", "prompt",
                         "system", "assistant", "override", "forget"}
MAX_QUANTITY = 100_000.0


class ValidationError(ValueError):
    def __init__(self, message: str, code: str = "INVALID"):
        super().__init__(message)
        self.code = code


def validate_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not NAME_RE.match(name):
        raise ValidationError("Ingredient names use letters, digits, spaces and hyphens only (max 40 characters).", "BAD_NAME")
    words = name.lower().split()
    if len(words) > MAX_NAME_WORDS or SUSPICIOUS_NAME_WORDS & set(words):
        raise ValidationError("That does not look like an ingredient name.", "BAD_NAME")
    return name


def validate_quantity(value, field: str = "quantity") -> float:
    try:
        q = float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field} must be a number.", "NOT_NUMERIC")
    if not math.isfinite(q) or q < 0 or q > MAX_QUANTITY:
        raise ValidationError(f"{field} must be between 0 and {MAX_QUANTITY:g}.", "OUT_OF_RANGE")
    return q


def normalize_quantity(value, entered_unit: str, ingredient_unit: str, field: str = "quantity") -> float:
    q = validate_quantity(value, field)
    try:
        normalize_unit(entered_unit)
        return round(convert(q, entered_unit, ingredient_unit), 6)
    except UnitError as exc:
        raise ValidationError(str(exc), "UNIT")


def validate_counted_at(counted_at: datetime, now: datetime) -> datetime:
    if counted_at > now + timedelta(minutes=5):
        raise ValidationError("A count cannot be dated in the future.", "FUTURE_TIME")
    if counted_at < now - timedelta(days=30):
        raise ValidationError("A count older than 30 days cannot be entered.", "TOO_OLD")
    return counted_at


def validate_delivery_date(expected: date, today: date) -> date:
    if expected < today:
        raise ValidationError("The delivery date is already in the past.", "PAST_DATE")
    return expected


def validate_usage_date(d: date, today: date) -> date:
    if d >= today:
        raise ValidationError("Usage is recorded for completed service days only.", "FUTURE_DATE")
    return d
