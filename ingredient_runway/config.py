"""Versioned rule configuration (NFR-13). Every change is stored as a new version and logged."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields, replace


@dataclass(frozen=True)
class RulesConfig:
    freshness_hours: float = 24          # count older than this -> Needs Verification
    min_history_days: int = 14           # fewer usage records -> Needs Verification
    full_history_days: int = 28          # below this, confidence steps down
    pace_window_days: int = 3            # recent service days used for the pace ratio
    pace_clamp_low: float = 0.80
    pace_clamp_high: float = 1.50
    high_factor: float = 1.25            # high case when spread is unavailable
    urgent_runway: float = 1.0           # Shortage Likely and runway below this = urgent
    escalation_minutes: int = 60         # urgent alert unreviewed this long -> Owner
    reminder_hours: float = 4            # non-urgent unreviewed -> reminder to Manager
    baseline_obs: int = 4                # same-weekday observations used for the baseline
    min_weekday_obs: int = 2             # fewer -> fall back to the overall mean
    min_spread_obs: int = 3              # fewer -> spread unavailable
    overall_mean_days: int = 14
    lookback_days: int = 56
    open_weekdays: tuple = (0, 1, 2, 3, 4, 5, 6)   # Monday=0
    ai_timeout_seconds: float = 20
    explanation_max_chars: int = 600

    def to_json(self) -> str:
        d = asdict(self)
        d["open_weekdays"] = list(self.open_weekdays)
        return json.dumps(d, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "RulesConfig":
        raw = json.loads(text)
        names = {f.name for f in fields(cls)}
        raw = {k: v for k, v in raw.items() if k in names}
        if "open_weekdays" in raw:
            raw["open_weekdays"] = tuple(raw["open_weekdays"])
        return cls(**raw)

    def with_changes(self, **changes) -> "RulesConfig":
        names = {f.name for f in fields(self)}
        bad = set(changes) - names
        if bad:
            raise ValueError(f"unknown configuration keys: {sorted(bad)}")
        new = replace(self, **changes)
        new.validate()
        return new

    def validate(self) -> None:
        if not (0 < self.pace_clamp_low <= 1.0 <= self.pace_clamp_high):
            raise ValueError("pace clamp must satisfy 0 < low <= 1 <= high")
        if self.high_factor < 1.0:
            raise ValueError("high_factor must be at least 1.0")
        if self.min_history_days < 3 or self.freshness_hours <= 0:
            raise ValueError("min_history_days must be >= 3 and freshness_hours > 0")
        if self.escalation_minutes <= 0 or self.reminder_hours <= 0:
            raise ValueError("escalation and reminder windows must be positive")
        if not self.open_weekdays or any(d not in range(7) for d in self.open_weekdays):
            raise ValueError("open_weekdays must be a non-empty subset of 0..6")


DEFAULTS = RulesConfig()
