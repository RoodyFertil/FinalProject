"""Seeds a database with demo users and the six-ingredient demo restaurant (invented data)."""
from __future__ import annotations

from datetime import datetime, time, timedelta

from . import synthetic
from .services import RunwayService

DEMO_USERS = [("Sam Staff", "staff@demo.test", "Staff"), ("Maria Manager", "manager@demo.test", "Manager"),
              ("Omar Owner", "owner@demo.test", "Owner")]
DEMO_PASSWORD = "demo-password"      # demo only; real deployments must create their own users


def seed(svc: RunwayService) -> None:
    users = {r: svc.create_user(n, e, r, DEMO_PASSWORD) for n, e, r in DEMO_USERS}
    mgr = users["Manager"]
    today = svc.clock.now().date()
    for spec in synthetic.demo_restaurant(today):
        iid = svc.add_ingredient(mgr, spec["name"], spec["unit"])
        for d, q in sorted(spec["usage"]):
            svc.record_usage(mgr, iid, d, q, source="demo")
        if spec["delivery_in"]:
            svc.set_delivery(mgr, iid, today + timedelta(days=spec["delivery_in"]), "Demo Supplier")
        svc.record_count(mgr, iid, spec["count"], counted_at=svc.clock.now() - timedelta(minutes=30))
