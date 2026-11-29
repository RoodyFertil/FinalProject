"""Synthetic restaurant data. Everything here is invented, seeded and reproducible.

It exists only because no real restaurant data was available (see docs/LIMITATIONS.md). Results obtained
on it say how the rules behave on *this* generator, not how they would behave in a real kitchen.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta

PROFILES = {
    # name: (weekday multipliers Mon..Sun, daily noise sd as fraction of mean, surge probability per cycle)
    "stable":   ([0.9, 0.9, 0.95, 1.0, 1.25, 1.35, 0.9], 0.08, 0.00),
    "weekend":  ([0.6, 0.6, 0.7, 0.9, 1.5, 1.8, 1.4], 0.12, 0.05),
    "volatile": ([0.9, 0.9, 1.0, 1.0, 1.2, 1.3, 1.0], 0.30, 0.10),
    "surging":  ([0.9, 0.9, 0.95, 1.0, 1.25, 1.35, 0.9], 0.12, 0.30),
}


@dataclass
class Series:
    name: str
    unit: str
    profile: str
    start: date
    usage: dict = field(default_factory=dict)       # date -> observed (censored) usage
    demand: dict = field(default_factory=dict)      # date -> true demand
    stock_morning: dict = field(default_factory=dict)   # date -> counted stock at open
    deliveries: list = field(default_factory=list)  # [date,...] delivery dates (start of day)
    stockout_day: dict = field(default_factory=dict)    # cycle start date -> first date stock ran out


def generate(seed: int, n_ingredients: int = 40, days: int = 150, start: date = date(2026, 1, 5)) -> list[Series]:
    rng = random.Random(seed)
    out = []
    names = list(PROFILES)
    for i in range(n_ingredients):
        profile = names[i % len(names)]
        mult, noise, p_surge = PROFILES[profile]
        base = rng.uniform(4, 30)
        cadence = rng.choice([2, 3, 4, 5, 7])
        cover = rng.uniform(0.95, 1.35)             # how generously the cook orders; <1.1 means thin buffers
        s = Series(f"ing{i:02d}", rng.choice(["kg", "l", "each"]), profile, start)
        stock, nxt, surge_left, surge = 0.0, 0, 0, 1.0
        cycle_start = None
        for d in range(days):
            day = start + timedelta(days=d)
            if d == nxt:                                           # delivery arrives, order-up-to level
                weekly_mean = base * sum(mult) / 7
                stock += weekly_mean * cadence * cover * rng.uniform(0.9, 1.1) + (stock <= 0) * 0
                s.deliveries.append(day)
                nxt = d + cadence
                cycle_start = day
                if rng.random() < p_surge:
                    surge_left, surge = rng.randint(2, cadence + 1), rng.uniform(1.3, 1.7)
            s.stock_morning[day] = stock
            dem = max(0.0, rng.gauss(base * mult[day.weekday()], base * mult[day.weekday()] * noise))
            if surge_left > 0:
                dem *= surge
                surge_left -= 1
            s.demand[day] = dem
            used = min(dem, stock)
            if dem > stock and cycle_start not in s.stockout_day:
                s.stockout_day[cycle_start] = day
            s.usage[day] = round(used, 2)
            stock -= used
        out.append(s)
    return out


def demo_restaurant(today: date) -> list[dict]:
    """A small, hand-shaped dataset for the live demo: 6 ingredients that hit each tier / NV reason."""
    def hist(base, weekend=1.4, days=30, noise=0.0, seed=0):
        r, rows = random.Random(seed), []
        for i in range(1, days + 1):
            d = today - timedelta(days=i)
            q = base * (weekend if d.weekday() in (4, 5) else 1.0) * (1 + r.uniform(-noise, noise))
            rows.append((d, round(q, 2)))
        return rows
    return [
        {"name": "Chicken breast", "unit": "kg", "usage": hist(10, 1.4, 30, 0.12, 1), "count": 22, "delivery_in": 4},
        {"name": "Roma tomatoes", "unit": "kg", "usage": hist(6, 1.3, 30, 0.10, 2), "count": 40, "delivery_in": 3},
        {"name": "Whole milk", "unit": "l", "usage": hist(12, 1.2, 30, 0.10, 3), "count": 30, "delivery_in": 3},
        {"name": "Fryer oil", "unit": "l", "usage": hist(8, 1.5, 30, 0.10, 4), "count": 14, "delivery_in": 4},
        {"name": "Basil", "unit": "kg", "usage": hist(1.0, 1.2, 8, 0.1, 5), "count": 3, "delivery_in": 3},   # short history
        {"name": "Flour", "unit": "kg", "usage": hist(9, 1.1, 30, 0.1, 6), "count": 60, "delivery_in": None},  # no delivery
    ]
