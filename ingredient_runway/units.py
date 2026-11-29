"""Unit normalisation (CP-1). Incompatible units are rejected at entry."""
from __future__ import annotations

_GROUPS = {
    "mass": {"g": 1.0, "kg": 1000.0, "oz": 28.349523125, "lb": 453.59237},
    "volume": {"ml": 1.0, "l": 1000.0, "cup": 236.588236, "qt": 946.352946, "gal": 3785.411784},
    "count": {"each": 1.0, "dozen": 12.0},
}
_UNIT_TO_GROUP = {u: g for g, units in _GROUPS.items() for u in units}


class UnitError(ValueError):
    pass


def normalize_unit(unit: str) -> str:
    u = (unit or "").strip().lower()
    aliases = {"lbs": "lb", "pound": "lb", "pounds": "lb", "ounce": "oz", "ounces": "oz",
               "liter": "l", "liters": "l", "litre": "l", "quart": "qt", "quarts": "qt",
               "gallon": "gal", "gallons": "gal", "ea": "each", "pc": "each", "pcs": "each"}
    u = aliases.get(u, u)
    if u not in _UNIT_TO_GROUP:
        raise UnitError(f"unknown unit '{unit}'")
    return u


def convert(quantity: float, from_unit: str, to_unit: str) -> float:
    f, t = normalize_unit(from_unit), normalize_unit(to_unit)
    if f == t:
        return quantity
    if _UNIT_TO_GROUP[f] != _UNIT_TO_GROUP[t]:
        raise UnitError(f"cannot convert {f} to {t}: different kinds of measure")
    group = _GROUPS[_UNIT_TO_GROUP[f]]
    return quantity * group[f] / group[t]
