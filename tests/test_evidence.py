"""T-06..T-08: Needs Verification. The system must not produce a tier when the inputs cannot support one."""
from datetime import timedelta

from conftest import NOW


def _nv(w, iid):
    row = next(r for r in w.svc.board(w.mgr) if r["ingredient_id"] == iid)
    return row


def test_T06_stale_count_30h(world):
    iid = world.stock("Salmon", counted_at=NOW - timedelta(hours=30))
    row = _nv(world, iid)
    assert row["status"] == "NEEDS_VERIFICATION" and "STALE_COUNT" in row["reasons"] and row["tier"] is None
    assert world.open_alert(iid) is None


def test_T07_missing_delivery(world):
    iid = world.stock("Salmon", with_delivery=False)
    row = _nv(world, iid)
    assert row["status"] == "NEEDS_VERIFICATION" and "NO_DELIVERY" in row["reasons"] and row["tier"] is None


def test_T08_ten_days_history(world):
    iid = world.stock("Salmon", days=10)
    row = _nv(world, iid)
    assert row["status"] == "NEEDS_VERIFICATION" and "SHORT_HISTORY" in row["reasons"] and row["tier"] is None


def test_passed_delivery_date(world):
    iid = world.stock("Salmon")
    world.clock.advance(days=3)
    world.svc.record_count(world.mgr, iid, 20)         # new count after the date has passed
    row = _nv(world, iid)
    assert "DELIVERY_PASSED" in row["reasons"]


def test_clearing_the_gap_clears_the_flag(world):
    iid = world.stock("Salmon", with_delivery=False)
    world.svc.set_delivery(world.mgr, iid, NOW.date() + timedelta(days=2))
    row = _nv(world, iid)
    assert row["status"] == "ACTIVE" and row["tier"] == "SHORTAGE_LIKELY"
    assert world.audit("verification_cleared")


def test_unit_conversion_at_entry(world):
    iid = world.stock("Rice", unit="lb", count=None)
    world.svc.record_count(world.mgr, iid, 16, "oz")           # 16 oz = 1 lb
    assert world.svc.store.current_count(iid)["quantity"] == 1.0
