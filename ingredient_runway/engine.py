"""C4 Runway Engine (CP-3). Pure, deterministic: same packet + same rules -> same result.

Implements processing rules 6-11 of Section 7.6. No randomness, no I/O, no AI.
"""
from __future__ import annotations

from .config import RulesConfig

EPS = 1e-9
SHORTAGE_LIKELY, AT_RISK, OK = "SHORTAGE_LIKELY", "AT_RISK", "OK"
TIER_LABEL = {SHORTAGE_LIKELY: "Shortage Likely", AT_RISK: "At Risk", OK: "OK"}


def runway_days(on_hand: float, daily: list[float]) -> float:
    """Service days until stock reaches zero, counting a fraction for the day it runs out.

    If stock lasts through every day in `daily`, the runway equals len(daily).
    """
    remaining = on_hand
    for i, use in enumerate(daily):
        if use > 0 and use >= remaining - EPS:
            return i + max(remaining, 0.0) / use
        remaining -= use
    return float(len(daily))


def compute(packet: dict, cfg: RulesConfig) -> dict:
    on_hand = float(packet["on_hand"])
    days = packet["days"]
    d = len(days)
    pace = float(packet["pace_ratio"])

    expected = [x["baseline"] * pace for x in days]                                   # rule 6
    high = [e + x["spread"] if x["spread"] is not None else e * cfg.high_factor        # rule 7
            for e, x in zip(expected, days)]

    r_exp, r_high = runway_days(on_hand, expected), runway_days(on_hand, high)         # rule 8
    sf_exp = max(0.0, sum(expected) - on_hand)
    sf_high = max(0.0, sum(high) - on_hand)

    if r_exp < d - EPS:                                                                # rule 9
        tier = SHORTAGE_LIKELY
    elif r_high < d - EPS:
        tier = AT_RISK
    else:
        tier = OK
    urgent = tier == SHORTAGE_LIKELY and r_exp < cfg.urgent_runway - EPS               # rule 10

    factors = []                                                                       # rule 11
    if packet["history_days"] < cfg.full_history_days:
        factors.append("history_under_28_days")
    if any(x["spread"] is None for x in days):
        factors.append("spread_unavailable")
    if packet.get("pace_clamped"):
        factors.append("pace_clamped")
    confidence = {0: "High", 1: "Medium"}.get(len(factors), "Low")

    return {
        "days_to_delivery": d, "on_hand": on_hand, "pace_ratio": pace,
        "expected_daily": expected, "high_daily": high,
        "expected_total": sum(expected), "high_total": sum(high),
        "runway_expected": r_exp, "runway_high": r_high, "margin": r_exp - d,
        "shortfall_expected": sf_exp, "shortfall_high": sf_high,
        "tier": tier, "urgent": urgent, "confidence": confidence, "confidence_factors": factors,
    }
