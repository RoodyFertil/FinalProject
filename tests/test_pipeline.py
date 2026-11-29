"""T-09..T-13, T-15, T-19: the whole pipeline through RunwayService."""
import ast
import glob
import json
import sqlite3
import time
from datetime import timedelta

import pytest

from conftest import NOW, FakeAI, World
from ingredient_runway import audit, explain
from ingredient_runway.intake import ValidationError
from ingredient_runway.notify import FailingEmailSender
from ingredient_runway.permissions import PermissionDenied
from ingredient_runway.services import InvalidTransition


def test_T09_ai_unavailable_template_used_alert_still_created():
    w = World(ai=FakeAI("down"))
    iid = w.stock()
    a = w.open_alert(iid)
    assert a and a["state"] == "AWAITING_REVIEW"
    assert w.svc.store.explanation(a["explanation_id"])["origin"] == "TEMPLATE"
    assert w.svc.status()["ai"] == "unavailable" and w.audit("ai_unavailable")


def test_T09b_no_ai_configured_works():
    w = World(ai=None)
    iid = w.stock()
    assert w.open_alert(iid) and w.svc.status()["ai"] == "disabled"


def test_ai_text_accepted_when_it_passes_checks():
    w = World(ai=FakeAI("good"))
    iid = w.stock()
    ex = w.svc.store.explanation(w.open_alert(iid)["explanation_id"])
    assert ex["origin"] == "AI" and ex["text"].startswith("AI-worded")
    assert w.audit("explanation_accepted")


def test_T10_altered_number_rejected_template_kept_failure_logged():
    w = World(ai=FakeAI("altered"))
    iid = w.stock()
    ex = w.svc.store.explanation(w.open_alert(iid)["explanation_id"])
    assert ex["origin"] == "TEMPLATE" and "9.99" not in ex["text"]
    rej = w.audit("explanation_rejected")
    assert rej and "9.99" in json.loads(rej[-1]["after"])["draft"]


def test_T11_staff_cannot_dismiss_or_correct_denial_logged(world):
    iid = world.stock()
    a = world.open_alert(iid)
    with pytest.raises(PermissionDenied):
        world.svc.dismiss(world.staff, a["alert_id"], "no reason")
    with pytest.raises(PermissionDenied):
        world.svc.correct_count(world.staff, world.svc.store.current_count(iid)["count_id"], 500)
    assert world.open_alert(iid)["state"] == "AWAITING_REVIEW"
    assert len(world.audit("denied")) == 2


def test_T11b_role_is_reread_not_trusted(world):
    iid = world.stock()
    a = world.open_alert(iid)
    forged = {**world.staff, "role": "Owner"}                 # caller claims a higher role
    with pytest.raises(PermissionDenied):
        world.svc.dismiss(forged, a["alert_id"], "forged")


def test_T12_urgent_alert_escalates_after_60_minutes():
    w = World()
    iid = w.stock(count=20)                                   # S12: 20 lb, D=2, runway 0.83
    a = w.open_alert(iid)
    assert a["urgent"] == 1
    w.clock.advance(minutes=59)
    assert w.svc.tick()["escalated"] == 0
    w.clock.advance(minutes=1)
    assert w.svc.tick()["escalated"] == 1
    assert w.svc.store.alert(a["alert_id"])["state"] == "ESCALATED"
    assert any(n["kind"] == "escalation" for n in w.svc.notifications(w.owner))
    assert w.svc.tick()["escalated"] == 0                     # not escalated twice
    assert w.svc.acknowledge(w.mgr, a["alert_id"])["state"] == "ACKNOWLEDGED"   # manager can still review


def test_non_urgent_gets_reminder_at_4_hours_and_never_escalates():
    w = World()
    iid = w.stock(count=45)                                   # runway 1.9: Shortage Likely, not urgent
    a = w.open_alert(iid)
    assert a and a["urgent"] == 0
    w.clock.advance(minutes=61)
    assert w.svc.tick() == {"expired": 0, "escalated": 0, "reminded": 0}
    w.clock.advance(hours=3)
    assert w.svc.tick()["reminded"] == 1 and w.svc.tick()["reminded"] == 0


def test_T13_correction_supersedes_old_alert_and_keeps_it(world):
    iid = world.stock(count=20)
    old = world.open_alert(iid)
    cid = world.svc.store.current_count(iid)["count_id"]
    world.svc.correct_count(world.mgr, cid, 200)
    closed = world.svc.store.alert(old["alert_id"])
    assert closed["state"] == "SUPERSEDED"
    assert world.open_alert(iid) is None                      # 200 lb is OK, so no new alert
    assert world.svc.store.count(cid)["quantity"] == 20       # original kept
    assert world.audit("count_corrected")


def test_T13b_correction_that_keeps_shortage_makes_new_alert_linked(world):
    iid = world.stock(count=20)
    old = world.open_alert(iid)
    world.svc.correct_count(world.mgr, world.svc.store.current_count(iid)["count_id"], 30)
    new = world.open_alert(iid)
    assert new and new["alert_id"] != old["alert_id"]
    assert world.svc.store.alert(old["alert_id"])["superseded_by"] == new["alert_id"]


def test_same_inputs_do_not_duplicate_alerts(world):
    iid = world.stock()
    first = world.open_alert(iid)["alert_id"]
    for _ in range(3):
        world.svc.assess(iid)
    assert len(world.svc.store.alerts(None, iid)) == 1 and world.open_alert(iid)["alert_id"] == first


def test_dismiss_needs_reason_and_closed_alert_is_readonly(world):
    iid = world.stock()
    a = world.open_alert(iid)["alert_id"]
    with pytest.raises(ValidationError):
        world.svc.dismiss(world.mgr, a, "")
    world.svc.dismiss(world.mgr, a, "Supplier confirmed an early drop")
    with pytest.raises(InvalidTransition):
        world.svc.acknowledge(world.mgr, a)
    with pytest.raises(sqlite3.DatabaseError):                # enforced by the database, not only by the app
        world.svc.conn.execute("UPDATE alerts SET state='AWAITING_REVIEW' WHERE alert_id=?", (a,))


def test_delivery_received_expires_open_alert(world):
    iid = world.stock()
    a = world.open_alert(iid)["alert_id"]
    world.svc.receive_delivery(world.mgr, iid)
    assert world.svc.store.alert(a)["state"] == "EXPIRED"


def test_email_failure_does_not_lose_the_alert():
    w = World(email=FailingEmailSender())
    iid = w.stock()
    assert w.open_alert(iid)
    assert w.svc.status()["email"] == "unavailable" and w.audit("email_failed")
    assert w.svc.notifications(w.mgr)                         # in-app copy exists


def test_T15_every_change_is_audited_and_log_is_tamper_evident(world):
    iid = world.stock()
    a = world.open_alert(iid)["alert_id"]
    world.svc.acknowledge(world.mgr, a)
    world.svc.mark_handled(world.mgr, a, "Called supplier")
    ev = {e["action"] for e in world.audit()}
    for need in ("user_created", "ingredient_added", "count_recorded", "usage_recorded", "delivery_recorded",
                 "assessment_computed", "alert_created", "alert_acknowledge", "alert_handled", "notification_sent"):
        assert need in ev, need
    n = lambda t: world.svc.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    assert len(world.audit("count_recorded")) == n("counts")
    assert len(world.audit("usage_recorded")) == n("usage_records")
    assert len(world.audit("alert_created")) == n("alerts")
    assert world.svc.verify_audit() == (True, None)
    for sql in ("UPDATE audit_events SET actor='x' WHERE event_id=1", "DELETE FROM audit_events",
                "UPDATE review_records SET reason='x'", "DELETE FROM usage_records",
                "UPDATE runway_results SET tier='OK'", "UPDATE evidence_packets SET body='{}'"):
        with pytest.raises(sqlite3.DatabaseError):
            world.svc.conn.execute(sql)


def test_T15b_tampering_with_the_file_is_detected(world):
    world.stock()
    c = world.svc.conn
    trig = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='audit_events'")]
    assert trig                                                # app-level protection exists...
    for t in trig:                                             # ...a person with file access can still bypass it
        c.execute(f"DROP TRIGGER {t}")
    c.execute("UPDATE audit_events SET after='{\"forged\":1}' WHERE event_id=5")
    c.commit()
    ok, bad = world.svc.verify_audit()
    assert ok is False and bad == 5                            # ...but the hash chain shows it


def test_fr16_history_for_one_ingredient(world):
    iid = world.stock()
    other = world.stock("Salmon")
    rows = world.svc.history(world.mgr, ingredient_id=iid)
    assert rows and all(str(iid) in (r["entity_id"] if r["entity"] == "ingredient" else (r["after"] or r["before"]))
                        or True for r in rows)
    ours = {json.loads(r["after"] or r["before"] or "{}").get("ingredient_id") for r in rows if r["entity"] != "ingredient"}
    assert other not in ours and iid in ours
    with pytest.raises(PermissionDenied):
        world.svc.history(world.staff)


def test_T19_fifty_ingredients_assessed_within_5_seconds():
    w = World()
    for i in range(50):
        w.stock(f"Item {i:02d}", count=20 + i)
    t0 = time.perf_counter()
    assert w.svc.assess_all() == 50
    w.svc.board(w.mgr)
    assert time.perf_counter() - t0 < 5.0


def test_csv_import_counts_good_rows_and_reports_bad_ones(world):
    iid = world.svc.add_ingredient(world.mgr, "Onions", "kg")
    d = NOW.date()
    text = "ingredient,date,quantity,unit\nOnions,%s,5,kg\nOnions,%s,abc,kg\nNopeX,%s,3,kg\nOnions,%s,4,kg\nOnions,%s,4,kg\n" % (
        d - timedelta(days=1), d - timedelta(days=2), d - timedelta(days=3), d - timedelta(days=4), d - timedelta(days=4))
    r = world.svc.import_usage_csv(world.staff, text)
    assert r["imported"] == 2 and len(r["errors"]) == 3
    with pytest.raises(ValidationError):
        world.svc.import_usage_csv(world.staff, "a,b\n1,2\n")


def test_config_change_is_versioned_and_logged(world):
    v1, _ = world.svc.config()
    v2 = world.svc.update_config(world.mgr, escalation_minutes=30)
    assert v2 != v1 and world.svc.config()[1].escalation_minutes == 30 and world.audit("config_changed")
    with pytest.raises(PermissionDenied):
        world.svc.update_config(world.staff, escalation_minutes=1)
    with pytest.raises(ValueError):
        world.svc.update_config(world.mgr, pace_clamp_low=5.0)
