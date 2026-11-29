"""C2 data access. Application-level write rules (the database triggers enforce the rest, CP-8)."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime

from .config import DEFAULTS, RulesConfig


def _d(text: str) -> date:
    return date.fromisoformat(text)


def _dt(text: str) -> datetime:
    return datetime.fromisoformat(text)


class Store:
    def __init__(self, conn: sqlite3.Connection):
        self.c = conn

    # ---- configuration (versioned)
    def current_config(self) -> tuple[int, RulesConfig]:
        row = self.c.execute("SELECT version, body FROM config_versions ORDER BY version DESC LIMIT 1").fetchone()
        if row is None:
            return 0, DEFAULTS
        return row["version"], RulesConfig.from_json(row["body"])

    def add_config_version(self, cfg: RulesConfig, changed_by: str, at: str) -> int:
        cur = self.c.execute("INSERT INTO config_versions(body, changed_by, changed_at) VALUES(?,?,?)",
                             (cfg.to_json(), changed_by, at))
        return cur.lastrowid

    # ---- users
    def create_user(self, name, email, role, password_hash) -> int:
        return self.c.execute("INSERT INTO users(name,email,role,password_hash) VALUES(?,?,?,?)",
                              (name, email.lower(), role, password_hash)).lastrowid

    def user(self, user_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        return dict(r) if r else None

    def user_by_email(self, email: str) -> dict | None:
        r = self.c.execute("SELECT * FROM users WHERE email=?", (email.lower(),)).fetchone()
        return dict(r) if r else None

    def users_with_role(self, role: str) -> list[dict]:
        return [dict(r) for r in self.c.execute("SELECT * FROM users WHERE role=? ORDER BY user_id", (role,))]

    # ---- ingredients
    def add_ingredient(self, name: str, unit: str) -> int:
        return self.c.execute("INSERT INTO ingredients(name, unit) VALUES(?,?)", (name, unit)).lastrowid

    def ingredient(self, ingredient_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM ingredients WHERE ingredient_id=?", (ingredient_id,)).fetchone()
        return self._ing(r)

    def ingredient_by_name(self, name: str) -> dict | None:
        r = self.c.execute("SELECT * FROM ingredients WHERE name=?", (name,)).fetchone()
        return self._ing(r)

    def ingredients(self) -> list[dict]:
        return [self._ing(r) for r in self.c.execute("SELECT * FROM ingredients ORDER BY name")]

    @staticmethod
    def _ing(r):
        if r is None:
            return None
        d = dict(r)
        d["nv_reasons"] = json.loads(d["nv_reasons"])
        return d

    def set_ingredient_status(self, ingredient_id: int, status: str, reasons: list[str]) -> None:
        self.c.execute("UPDATE ingredients SET status=?, nv_reasons=? WHERE ingredient_id=?",
                       (status, json.dumps(reasons), ingredient_id))

    # ---- counts
    def add_count(self, ingredient_id, quantity, unit, counted_at: datetime, entered_by, entered_at, corrects=None) -> int:
        return self.c.execute(
            "INSERT INTO counts(ingredient_id,quantity,unit,counted_at,entered_by,entered_at,corrects) VALUES(?,?,?,?,?,?,?)",
            (ingredient_id, quantity, unit, counted_at.isoformat(timespec="minutes"), entered_by, entered_at, corrects)).lastrowid

    def count(self, count_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM counts WHERE count_id=?", (count_id,)).fetchone()
        return self._count(r)

    def current_count(self, ingredient_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM counts WHERE ingredient_id=? AND superseded=0 "
                           "ORDER BY counted_at DESC, count_id DESC LIMIT 1", (ingredient_id,)).fetchone()
        return self._count(r)

    @staticmethod
    def _count(r):
        if r is None:
            return None
        d = dict(r)
        d["counted_at"] = _dt(d["counted_at"])
        return d

    def supersede_count(self, count_id: int) -> None:
        self.c.execute("UPDATE counts SET superseded=1 WHERE count_id=?", (count_id,))

    # ---- deliveries
    def add_delivery(self, ingredient_id, expected: date, supplier, entered_by, entered_at, corrects=None) -> int:
        return self.c.execute(
            "INSERT INTO deliveries(ingredient_id,expected_date,supplier,entered_by,entered_at,corrects) VALUES(?,?,?,?,?,?)",
            (ingredient_id, expected.isoformat(), supplier, entered_by, entered_at, corrects)).lastrowid

    def delivery(self, delivery_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM deliveries WHERE delivery_id=?", (delivery_id,)).fetchone()
        return self._deliv(r)

    def open_deliveries(self, ingredient_id: int) -> list[dict]:
        rows = self.c.execute("SELECT * FROM deliveries WHERE ingredient_id=? AND received=0 AND superseded=0 "
                              "ORDER BY expected_date", (ingredient_id,))
        return [self._deliv(r) for r in rows]

    @staticmethod
    def _deliv(r):
        if r is None:
            return None
        d = dict(r)
        d["expected_date"] = _d(d["expected_date"])
        return d

    def supersede_delivery(self, delivery_id: int) -> None:
        self.c.execute("UPDATE deliveries SET superseded=1 WHERE delivery_id=?", (delivery_id,))

    def mark_received(self, delivery_id: int) -> None:
        self.c.execute("UPDATE deliveries SET received=1 WHERE delivery_id=?", (delivery_id,))

    # ---- usage
    def add_usage(self, ingredient_id, day: date, quantity, source, entered_by, entered_at, corrects=None) -> int:
        return self.c.execute(
            "INSERT INTO usage_records(ingredient_id,date,quantity,source,entered_by,entered_at,corrects) VALUES(?,?,?,?,?,?,?)",
            (ingredient_id, day.isoformat(), quantity, source, entered_by, entered_at, corrects)).lastrowid

    def usage(self, usage_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM usage_records WHERE usage_id=?", (usage_id,)).fetchone()
        return self._usage(r)

    def current_usage(self, ingredient_id: int) -> list[dict]:
        rows = self.c.execute("SELECT * FROM usage_records WHERE ingredient_id=? AND superseded=0 ORDER BY date",
                              (ingredient_id,))
        return [self._usage(r) for r in rows]

    def usage_on(self, ingredient_id: int, day: date) -> dict | None:
        r = self.c.execute("SELECT * FROM usage_records WHERE ingredient_id=? AND date=? AND superseded=0",
                           (ingredient_id, day.isoformat())).fetchone()
        return self._usage(r)

    @staticmethod
    def _usage(r):
        if r is None:
            return None
        d = dict(r)
        d["date"] = _d(d["date"])
        return d

    def supersede_usage(self, usage_id: int) -> None:
        self.c.execute("UPDATE usage_records SET superseded=1 WHERE usage_id=?", (usage_id,))

    # ---- packets, results, explanations
    def add_packet(self, ingredient_id, built_at, digest, rules_version, body: dict) -> int:
        return self.c.execute(
            "INSERT INTO evidence_packets(ingredient_id,built_at,input_digest,rules_version,body) VALUES(?,?,?,?,?)",
            (ingredient_id, built_at, digest, rules_version, json.dumps(body, sort_keys=True))).lastrowid

    def packet(self, packet_id: int) -> dict:
        r = self.c.execute("SELECT * FROM evidence_packets WHERE packet_id=?", (packet_id,)).fetchone()
        d = dict(r)
        d["body"] = json.loads(d["body"])
        return d

    def latest_result(self, ingredient_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM runway_results WHERE ingredient_id=? ORDER BY result_id DESC LIMIT 1",
                           (ingredient_id,)).fetchone()
        return self._result(r)

    def result_for_digest(self, ingredient_id: int, digest: str) -> dict | None:
        r = self.c.execute(
            "SELECT rr.* FROM runway_results rr JOIN evidence_packets ep ON ep.packet_id=rr.packet_id "
            "WHERE rr.ingredient_id=? AND ep.input_digest=? ORDER BY rr.result_id DESC LIMIT 1",
            (ingredient_id, digest)).fetchone()
        return self._result(r)

    def result(self, result_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM runway_results WHERE result_id=?", (result_id,)).fetchone()
        return self._result(r)

    def add_result(self, packet_id, ingredient_id, computed_at, body: dict, rules_version) -> int:
        return self.c.execute(
            "INSERT INTO runway_results(packet_id,ingredient_id,computed_at,tier,urgent,confidence,rules_version,body)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (packet_id, ingredient_id, computed_at, body["tier"], int(body["urgent"]), body["confidence"],
             rules_version, json.dumps(body, sort_keys=True))).lastrowid

    @staticmethod
    def _result(r):
        if r is None:
            return None
        d = dict(r)
        d["body"] = json.loads(d["body"])
        return d

    def add_explanation(self, result_id, text, origin, prompt_version, check_status, failures, at) -> int:
        return self.c.execute(
            "INSERT INTO explanations(result_id,text,origin,prompt_version,check_status,check_failures,created_at)"
            " VALUES(?,?,?,?,?,?,?)", (result_id, text, origin, prompt_version, check_status,
                                       json.dumps(failures), at)).lastrowid

    def explanation(self, explanation_id: int | None) -> dict | None:
        if explanation_id is None:
            return None
        r = self.c.execute("SELECT * FROM explanations WHERE explanation_id=?", (explanation_id,)).fetchone()
        if r is None:
            return None
        d = dict(r)
        d["check_failures"] = json.loads(d["check_failures"])
        return d

    # ---- alerts, reviews
    def add_alert(self, result_id, ingredient_id, urgent, created_at, explanation_id) -> int:
        return self.c.execute(
            "INSERT INTO alerts(result_id,ingredient_id,state,urgent,created_at,explanation_id) VALUES(?,?,?,?,?,?)",
            (result_id, ingredient_id, "AWAITING_REVIEW", int(urgent), created_at, explanation_id)).lastrowid

    def alert(self, alert_id: int) -> dict | None:
        r = self.c.execute("SELECT * FROM alerts WHERE alert_id=?", (alert_id,)).fetchone()
        return dict(r) if r else None

    def alerts(self, states=None, ingredient_id=None) -> list[dict]:
        q, args = "SELECT * FROM alerts WHERE 1=1", []
        if states:
            q += f" AND state IN ({','.join('?' * len(states))})"
            args += list(states)
        if ingredient_id is not None:
            q += " AND ingredient_id=?"
            args.append(ingredient_id)
        return [dict(r) for r in self.c.execute(q + " ORDER BY urgent DESC, alert_id DESC", args)]

    def update_alert(self, alert_id: int, **fields) -> None:
        sets = ", ".join(f"{k}=?" for k in fields)
        self.c.execute(f"UPDATE alerts SET {sets} WHERE alert_id=?", (*fields.values(), alert_id))

    def add_review(self, alert_id, actor_id, action, reason, at) -> int:
        return self.c.execute("INSERT INTO review_records(alert_id,actor_id,action,reason,at) VALUES(?,?,?,?,?)",
                              (alert_id, actor_id, action, reason, at)).lastrowid

    def reviews(self, alert_id: int) -> list[dict]:
        return [dict(r) for r in self.c.execute(
            "SELECT rv.*, u.name AS actor_name FROM review_records rv JOIN users u ON u.user_id=rv.actor_id "
            "WHERE alert_id=? ORDER BY review_id", (alert_id,))]

    # ---- notifications
    def add_notification(self, alert_id, user_id, channel, kind, subject, body, at, status) -> int:
        return self.c.execute(
            "INSERT INTO notifications(alert_id,recipient_user_id,channel,kind,subject,body,created_at,status)"
            " VALUES(?,?,?,?,?,?,?,?)", (alert_id, user_id, channel, kind, subject, body, at, status)).lastrowid

    def notifications_for(self, user_id: int, channel="in_app") -> list[dict]:
        return [dict(r) for r in self.c.execute(
            "SELECT * FROM notifications WHERE recipient_user_id=? AND channel=? ORDER BY notification_id DESC",
            (user_id, channel))]

    def all_notifications(self) -> list[dict]:
        return [dict(r) for r in self.c.execute("SELECT * FROM notifications ORDER BY notification_id")]

    def mark_notification_read(self, notification_id: int, at: str) -> None:
        self.c.execute("UPDATE notifications SET read_at=? WHERE notification_id=?", (at, notification_id))

    # ---- audit reads
    def audit(self, entity=None, entity_id=None, limit=500) -> list[dict]:
        q, args = "SELECT * FROM audit_events WHERE 1=1", []
        if entity:
            q += " AND entity=?"
            args.append(entity)
        if entity_id is not None:
            q += " AND entity_id=?"
            args.append(str(entity_id))
        return [dict(r) for r in self.c.execute(q + " ORDER BY event_id DESC LIMIT ?", (*args, limit))]
