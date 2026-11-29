"""Backtest of the deterministic rules on synthetic data (Section 8 evidence E-3).

Question answered: "of the stock-outs that were possible to see coming, how many did the system flag on an
earlier morning, and at what cost in alerts?" Results are reported as measured; nothing here is tuned to a target.

Definitions (fixed before running, see docs/backtest_results.md):
  cycle           one delivery to the next. A morning count is entered every day of the cycle.
  stock-out       demand exceeds on-hand stock on some day of the cycle (first such day = S).
  catchable       S is after the first morning of the cycle (an earlier morning exists to warn on).
  caught          on some morning strictly before S, the engine tier was Shortage Likely or At Risk.
  lead time       days between the first flagging morning and S.
  false alert     a cycle with a flag but no stock-out.
Mornings with fewer than min_history_days of usage, or with no delivery in view, are not scored (the product
would show Needs Verification there, which is its own, separately reported, outcome).
"""
from __future__ import annotations

import statistics
from datetime import datetime, time, timedelta

from . import engine, evidence, synthetic
from .config import DEFAULTS, RulesConfig

WARMUP = 35


def run(seed: int = 7, n_ingredients: int = 40, days: int = 150, cfg: RulesConfig = DEFAULTS) -> dict:
    series = synthetic.generate(seed, n_ingredients, days)
    per_profile: dict[str, dict] = {}
    total = {"cycles": 0, "stockouts": 0, "day0": 0, "catchable": 0, "caught": 0, "false_cycles": 0,
             "flag_cycles": 0, "nv_mornings": 0, "mornings": 0, "alerts": 0, "lead": []}
    for s in series:
        agg = per_profile.setdefault(s.profile, {"cycles": 0, "stockouts": 0, "day0": 0, "catchable": 0,
                                                 "caught": 0, "false_cycles": 0, "flag_cycles": 0, "lead": []})
        dels = s.deliveries
        ing = {"ingredient_id": 1, "name": s.name, "unit": s.unit}
        for k, d0 in enumerate(dels[:-1]):
            d1 = dels[k + 1]
            if (d0 - s.start).days < WARMUP:
                continue
            first_flag = None
            so = s.stockout_day.get(d0)
            day = d0
            last_scored = so if so else d1
            while day < d1 and (so is None or day < so):
                total["mornings"] += 1
                usage = [{"usage_id": i, "date": u, "quantity": q} for i, (u, q) in enumerate(sorted(s.usage.items()))
                         if u < day]
                count = {"count_id": 1, "quantity": s.stock_morning[day], "unit": s.unit,
                         "counted_at": datetime.combine(day, time(8, 0)), "entered_by": 1}
                deliv = [{"delivery_id": 1, "expected_date": d1, "supplier": ""}]
                pk, reasons = evidence.build_packet(ing, count, deliv, usage, datetime.combine(day, time(9, 0)),
                                                    cfg, "bt")
                if pk is None:
                    total["nv_mornings"] += 1
                else:
                    res = engine.compute(pk, cfg)
                    if res["tier"] in (engine.SHORTAGE_LIKELY, engine.AT_RISK) and first_flag is None:
                        first_flag = day
                day += timedelta(days=1)
            for tgt in (agg, total):
                tgt["cycles"] += 1
                if first_flag:
                    tgt["flag_cycles"] += 1
                if so:
                    tgt["stockouts"] += 1
                    if so == d0:
                        tgt["day0"] += 1
                    else:
                        tgt["catchable"] += 1
                        if first_flag:
                            tgt["caught"] += 1
                            tgt["lead"].append((so - first_flag).days)
                elif first_flag:
                    tgt["false_cycles"] += 1
    return {"seed": seed, "n_ingredients": n_ingredients, "days": days, "total": total, "profiles": per_profile,
            "config": cfg.to_json()}


def _rate(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


def render(r: dict) -> str:
    t = r["total"]
    lines = [
        "# Backtest results (synthetic data)", "",
        f"Seed {r['seed']}, {r['n_ingredients']} ingredients, {r['days']} days each, {WARMUP}-day warm-up not scored.",
        "Command: `python -m ingredient_runway backtest`. Re-running with the same seed gives the same numbers.", "",
        "**This is a test of the rules against a data generator I wrote. It is not evidence about real restaurants.** "
        "The generator and the rules were written by the same author; see docs/LIMITATIONS.md.", "",
        "## Headline", "",
        "| Measure | Value |", "|---|---|",
        f"| Delivery cycles scored | {t['cycles']} |",
        f"| Cycles with a stock-out | {t['stockouts']} |",
        f"| Stock-outs on the first morning of the cycle (nothing earlier to warn on; excluded from the target) | {t['day0']} |",
        f"| Catchable stock-outs | {t['catchable']} |",
        f"| Catchable stock-outs flagged on an earlier morning | {t['caught']} ({_rate(t['caught'], t['catchable'])}) |",
        f"| Median / min lead time before the stock-out (days) | "
        f"{statistics.median(t['lead']) if t['lead'] else 'n/a'} / {min(t['lead']) if t['lead'] else 'n/a'} |",
        f"| Cycles flagged but no stock-out occurred | {t['false_cycles']} of {t['cycles'] - t['stockouts']} "
        f"stock-out-free cycles ({_rate(t['false_cycles'], t['cycles'] - t['stockouts'])}) |",
        f"| Mornings where the system would say Needs Verification | {t['nv_mornings']} of {t['mornings']} |", "",
        "Target from the Solution Design Report: at least 80% of catchable stock-outs flagged. "
        + ("**Met on this data.**" if t["catchable"] and t["caught"] / t["catchable"] >= 0.8
           else "**Not met on this data** (or too few events to say)."), "",
        "## By demand profile", "",
        "| Profile | Cycles | Stock-outs | Catchable | Caught | Recall | Flag with no stock-out |", "|---|---|---|---|---|---|---|"]
    for name, a in sorted(r["profiles"].items()):
        lines.append(f"| {name} | {a['cycles']} | {a['stockouts']} | {a['catchable']} | {a['caught']} | "
                     f"{_rate(a['caught'], a['catchable'])} | {a['false_cycles']} |")
    lines += ["", "## How to read this", "",
              "- Recall is measured only on catchable stock-outs. Stock-outs already present on the first morning "
              "of a cycle are reported but cannot be warned about by a morning count.",
              "- Counts are assumed correct and entered every morning. The product works with less frequent counts; "
              "this backtest does not model that, so real recall is likely lower.",
              "- Usage during a stock-out is censored (you cannot use what you do not have), as in a real kitchen.",
              "- Flagged-with-no-stock-out cycles are not all false alarms: a flag may have led staff to act. "
              "The synthetic cooks here never act, so the measure is an upper bound on alert noise.", ""]
    return "\n".join(lines)
