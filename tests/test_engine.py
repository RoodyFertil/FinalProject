"""T-01..T-05: golden scenarios from Section 7.6, computed by the engine from hand-built packets."""
import pytest

from ingredient_runway import engine
from ingredient_runway.config import DEFAULTS


def packet(on_hand, baselines, spread, pace, history=56, clamped=False):
    days = [{"baseline": b, "spread": spread} for b in baselines]
    return {"on_hand": on_hand, "days": days, "pace_ratio": pace, "pace_clamped": clamped, "history_days": history}


def test_T01_s1_chicken():
    r = engine.compute(packet(40, [22, 24, 26, 28], 3, 1.08), DEFAULTS)
    assert r["runway_expected"] == pytest.approx(1.63, abs=0.005)
    assert r["runway_high"] == pytest.approx(1.46, abs=0.005)
    assert r["shortfall_expected"] == pytest.approx(68, abs=0.05)
    assert r["shortfall_high"] == pytest.approx(80, abs=0.05)
    assert r["expected_total"] == pytest.approx(108.0, abs=0.01)
    assert r["tier"] == engine.SHORTAGE_LIKELY and not r["urgent"] and r["confidence"] == "High"


def test_T02_s2_salmon_at_risk():
    r = engine.compute(packet(70, [20, 22, 24], 4, 1.0), DEFAULTS)
    assert r["runway_expected"] == pytest.approx(3.00) and r["runway_high"] == pytest.approx(2.71, abs=0.005)
    assert r["tier"] == engine.AT_RISK


def test_T03_s3_romaine_ok():
    r = engine.compute(packet(90, [18, 20], 3, 1.0), DEFAULTS)
    assert r["runway_expected"] == pytest.approx(2.0) and r["runway_high"] == pytest.approx(2.0)
    assert r["tier"] == engine.OK


def test_T04_s6_exact_boundary_is_ok():
    r = engine.compute(packet(50, [25, 25], 0, 1.0), DEFAULTS)
    assert r["runway_expected"] == pytest.approx(2.0) and r["tier"] == engine.OK


def test_T05_s8_same_stock_different_pace():
    a = engine.compute(packet(120, [30] * 4, 3, 1.00), DEFAULTS)
    b = engine.compute(packet(120, [30] * 4, 3, 1.35), DEFAULTS)
    assert a["tier"] == engine.AT_RISK and a["runway_expected"] == pytest.approx(4.0)
    assert a["runway_high"] == pytest.approx(3.64, abs=0.005)
    assert b["tier"] == engine.SHORTAGE_LIKELY
    assert b["runway_expected"] == pytest.approx(2.96, abs=0.005) and b["runway_high"] == pytest.approx(2.76, abs=0.005)


def test_s12_urgent_boundary():
    r = engine.compute(packet(20, [24, 26], 3, 1.0), DEFAULTS)
    assert r["runway_expected"] == pytest.approx(0.83, abs=0.005) and r["runway_high"] == pytest.approx(0.74, abs=0.005)
    assert r["tier"] == engine.SHORTAGE_LIKELY and r["urgent"]
    just = engine.compute(packet(24, [24, 26], 0, 1.0), DEFAULTS)       # runway exactly 1.0 is not urgent
    assert just["runway_expected"] == pytest.approx(1.0) and not just["urgent"]


def test_confidence_steps():
    base = packet(40, [22, 24], 3, 1.0)
    assert engine.compute(base, DEFAULTS)["confidence"] == "High"
    assert engine.compute({**base, "history_days": 20}, DEFAULTS)["confidence"] == "Medium"
    assert engine.compute({**base, "history_days": 20, "pace_clamped": True}, DEFAULTS)["confidence"] == "Low"
    nospread = {**base, "days": [{"baseline": 22, "spread": None}, {"baseline": 24, "spread": None}]}
    r = engine.compute(nospread, DEFAULTS)
    assert r["confidence"] == "Medium" and r["high_daily"][0] == pytest.approx(22 * 1.25)


def test_engine_is_deterministic():
    p = packet(40, [22, 24, 26, 28], 3, 1.08)
    assert engine.compute(p, DEFAULTS) == engine.compute(p, DEFAULTS)
