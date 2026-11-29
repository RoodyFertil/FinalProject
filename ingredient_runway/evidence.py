"""C3 Evidence Builder (CP-2).

Turns stored records into an Evidence Packet with source references, or reports why the
ingredient must be marked Needs Verification (rule 1). Pure function: no database access.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from statistics import mean, stdev

from .calendar_utils import service_dates
from .config import RulesConfig

NV_REASON_TEXT = {
    "NO_COUNT": "No count has been entered.",
    "STALE_COUNT": "The latest count is too old to trust.",
    "UNIT_MISMATCH": "The count unit does not match the ingredient's unit.",
    "NO_DELIVERY": "No upcoming delivery date has been entered.",
    "DELIVERY_PASSED": "The recorded delivery date is not after the count date.",
    "SHORT_HISTORY": "There is not enough usage history yet.",
}


def _baseline(weekday: int, rows_before: list[dict], cfg: RulesConfig):
    """Rules 3 and 4. Returns (baseline, spread, source usage ids)."""
    same = [r for r in rows_before if r["date"].weekday() == weekday][-cfg.baseline_obs:]
    if len(same) >= cfg.min_weekday_obs:
        vals = [r["quantity"] for r in same]
        spread = stdev(vals) if len(same) >= cfg.min_spread_obs else None
        return mean(vals), spread, [r["usage_id"] for r in same]
    last = rows_before[-cfg.overall_mean_days:]
    if not last:
        return None, None, []
    return mean(r["quantity"] for r in last), None, [r["usage_id"] for r in last]


def build_packet(ingredient: dict, count: dict | None, deliveries: list[dict],
                 usage: list[dict], now: datetime, cfg: RulesConfig, rules_version: str):
    """Returns (packet, []) or (None, [reason codes]).

    count:      {count_id, quantity, unit, counted_at(datetime), entered_by}
    deliveries: current, not-received deliveries {delivery_id, expected_date(date), supplier}
    usage:      current usage rows {usage_id, date(date), quantity}
    """
    reasons: list[str] = []
    if count is None:
        return None, ["NO_COUNT"]
    if now - count["counted_at"] > timedelta(hours=cfg.freshness_hours):
        reasons.append("STALE_COUNT")
    if count["unit"] != ingredient["unit"]:
        reasons.append("UNIT_MISMATCH")

    count_date: date = count["counted_at"].date()
    upcoming = sorted((x for x in deliveries if x["expected_date"] > count_date),
                      key=lambda x: x["expected_date"])
    if upcoming:
        delivery = upcoming[0]
    else:
        delivery = None
        reasons.append("DELIVERY_PASSED" if deliveries else "NO_DELIVERY")

    window_start = count_date - timedelta(days=cfg.lookback_days)
    rows = sorted((u for u in usage if window_start <= u["date"] < count_date), key=lambda u: u["date"])
    if len(rows) < cfg.min_history_days:
        reasons.append("SHORT_HISTORY")
    if reasons:
        return None, reasons

    covered = service_dates(count_date, delivery["expected_date"], cfg.open_weekdays)
    days, used_ids = [], set()
    for dt in covered:
        base, spread, ids = _baseline(dt.weekday(), rows, cfg)
        days.append({"date": dt.isoformat(), "weekday": dt.weekday(), "baseline": base,
                     "spread": spread, "source_usage_ids": ids})
        used_ids.update(ids)

    # Rule 5: recent pace ratio over the last N usage records, clamped.
    recent = rows[-cfg.pace_window_days:]
    actual = base_sum = 0.0
    pace_ids = []
    for rec in recent:
        before = [r for r in rows if r["date"] < rec["date"]]
        b, _, ids = _baseline(rec["date"].weekday(), before, cfg)
        if b is None:
            continue
        actual += rec["quantity"]
        base_sum += b
        pace_ids.append(rec["usage_id"])
        used_ids.update(ids)
    used_ids.update(pace_ids)
    raw = actual / base_sum if base_sum > 0 else 1.0
    pace = max(cfg.pace_clamp_low, min(cfg.pace_clamp_high, raw))

    packet = {
        "ingredient_id": ingredient["ingredient_id"], "ingredient_name": ingredient["name"],
        "unit": ingredient["unit"], "built_at": now.isoformat(timespec="seconds"),
        "on_hand": count["quantity"],
        "count_ref": {"count_id": count["count_id"], "quantity": count["quantity"], "unit": count["unit"],
                      "counted_at": count["counted_at"].isoformat(timespec="minutes"),
                      "entered_by": count["entered_by"]},
        "delivery_ref": {"delivery_id": delivery["delivery_id"],
                         "expected_date": delivery["expected_date"].isoformat(),
                         "supplier": delivery.get("supplier", "")},
        "days": days, "days_to_delivery": len(days),
        "pace_ratio": pace, "pace_ratio_raw": raw, "pace_clamped": abs(pace - raw) > 1e-12,
        "pace_usage_ids": pace_ids, "history_days": len(rows),
        "usage_refs": sorted(used_ids), "warnings": [], "rules_version": rules_version,
    }
    by_id = {u["usage_id"]: u["quantity"] for u in rows}
    digest_src = {"count": count["count_id"], "delivery": delivery["delivery_id"],
                  "usage": [(i, by_id.get(i)) for i in sorted(used_ids)], "rules": rules_version,
                  "history": len(rows)}
    packet["input_digest"] = hashlib.sha256(json.dumps(digest_src, sort_keys=True).encode()).hexdigest()
    return packet, []
