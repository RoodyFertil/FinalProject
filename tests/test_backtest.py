"""T-18: backtest on the synthetic dataset, plus unit-level checks of helpers."""
from datetime import date

import pytest

from ingredient_runway import backtest, units
from ingredient_runway.calendar_utils import service_dates
from ingredient_runway.config import DEFAULTS


def test_T18_backtest_meets_stated_target_and_is_reproducible():
    a, b = backtest.run(seed=7), backtest.run(seed=7)
    assert a["total"] == b["total"]
    t = a["total"]
    assert t["catchable"] >= 50, "too few events for the rate to mean anything"
    assert t["caught"] / t["catchable"] >= 0.80
    assert "Not met" not in backtest.render(a)


def test_backtest_other_seed_runs():
    assert backtest.run(seed=11, n_ingredients=12)["total"]["cycles"] > 0


def test_units():
    assert units.convert(16, "oz", "lb") == pytest.approx(1.0)
    assert units.convert(1, "kg", "g") == pytest.approx(1000)
    with pytest.raises(units.UnitError):
        units.convert(1, "kg", "l")


def test_service_dates_exclusive_end():
    d = service_dates(date(2026, 3, 10), date(2026, 3, 14), tuple(range(7)))
    assert [x.day for x in d] == [10, 11, 12, 13]


def test_config_validates():
    with pytest.raises(ValueError):
        DEFAULTS.with_changes(freshness_hours=-1)
    assert DEFAULTS.from_json(DEFAULTS.to_json()) == DEFAULTS
