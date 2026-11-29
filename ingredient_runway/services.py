"""Orchestration of the whole pipeline (Section 7.10): C1 -> C2 -> C3 -> C4 -> C5 -> C6 -> C7/C8, audited by C9.

There is deliberately no function anywhere in this package that creates, drafts, suggests or
sends a purchase order (FR-08, NFR-08). Alerts are created only by `_create_alert`, and only
after the Output Checker (C6) has passed the explanation text.
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
from datetime import date, datetime
from functools import wraps

from werkzeug.security import check_password_hash, generate_password_hash

from . import audit, db, engine, evidence, explain, intake, units
from .checker import check_explanation
from .clock import Clock
from .config import DEFAULTS, RulesConfig
from .db import CLOSED_STATES, OPEN_STATES
from .engine import AT_RISK, OK, SHORTAGE_LIKELY, TIER_LABEL
from .notify import OutboxEmailSender
from .permissions import PermissionDenied, can
from .store import Store

TIER_RANK = {SHORTAGE_LIKELY: 1, AT_RISK: 2, "NEEDS_VERIFICATION": 3, OK: 4}


class InvalidTransition(Exception):
    pass


def _locked(fn):
    @wraps(fn)
    def wrapper(self, *a, **kw):
        with self._lock:
            return fn(self, *a, **kw)
    return wrapper


class RunwayService:
    def __init__(self, db_path: str = ":memory:", clock: Clock | None = None,
                 ai: explain.Provider | None = None, email=None, ai_async: bool = False):
        self.conn = db.connect(db_path)
        self.store = Store(self.conn)
        self.clock = clock or Clock()
        self.ai = ai
        self.email = email or OutboxEmailSender()
        self.ai_async = ai_async
        self._lock = threading.RLock()
        self._ai_status = "disabled" if ai is None else "ok"
        self._email_status = "ok"
        if self.store.current_config()[0] == 0:
            with self.conn:
                self.store.add_config_version(DEFAULTS, "system", self._now_iso())

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return self.clock.now()

    def _now_iso(self) -> str:
        return self._now().isoformat(timespec="seconds")

    def _audit(self, actor, action, entity, entity_id, before=None, after=None) -> None:
        who = f"user:{actor['user_id']}" if isinstance(actor, dict) else (actor or "system")
        audit.log(self.conn, self._now_iso(), who, action, entity, entity_id, before, after)

    def _config(self) -> tuple[str, RulesConfig]:
        v, cfg = self.store.current_config()
        return f"cfg-v{v}", cfg

    def _require(self, actor, action: str) -> dict:
        fresh = self.store.user(actor["user_id"]) if actor else None   # role is re-read, never trusted
        if fresh is None or not can(fresh["role"], action):
            with self.conn:
                self._audit(actor if actor else "anonymous", "denied", "permission", action,
                            after={"action": action, "role": (fresh or {}).get("role")})
            raise PermissionDenied(f"not permitted: {action}")
        return fresh

    # ------------------------------------------------------------------ users
    @_locked
    def create_user(self, name: str, email: str, role: str, password: str) -> dict:
        with self.conn:
            uid = self.store.create_user(name, email, role, generate_password_hash(password))
            self._audit("system", "user_created", "user", uid, after={"name": name, "role": role})
        return self.store.user(uid)

    @_locked
    def authenticate(self, email: str, password: str) -> dict | None:
        u = self.store.user_by_email(email or "")
        if u and check_password_hash(u["password_hash"], password or ""):
            return u
        with self.conn:
            self._audit("anonymous", "login_failed", "user", email or "", after={"email": email})
        return None

    # ------------------------------------------------------------------ C1 intake
    @_locked
    def add_ingredient(self, actor, name: str, unit: str) -> int:
        actor = self._require(actor, "enter_data")
        name = intake.validate_name(name)
        try:
            unit = units.normalize_unit(unit)
        except units.UnitError as exc:
            raise intake.ValidationError(str(exc), "BAD_UNIT")
        with self.conn:
            if self.store.ingredient_by_name(name):
                raise intake.ValidationError("That ingredient already exists.", "DUPLICATE")
            iid = self.store.add_ingredient(name, unit)
            self._audit(actor, "ingredient_added", "ingredient", iid,
                        after={"ingredient_id": iid, "name": name, "unit": unit})
        return iid

    @_locked
    def record_count(self, actor, ingredient_id: int, quantity, unit: str | None = None,
                     counted_at: datetime | None = None) -> int:
        actor = self._require(actor, "enter_data")
        ing = self._ingredient(ingredient_id)
        now = self._now()
        counted_at = intake.validate_counted_at(counted_at or now, now)
        qty = intake.normalize_quantity(quantity, unit or ing["unit"], ing["unit"])
        with self.conn:
            cid = self.store.add_count(ingredient_id, qty, ing["unit"], counted_at, actor["user_id"], self._now_iso())
            self._audit(actor, "count_recorded", "count", cid,
                        after={"ingredient_id": ingredient_id, "quantity": qty, "unit": ing["unit"],
                               "counted_at": counted_at.isoformat(timespec="minutes")})
        self._assess(ingredient_id, f"count {cid}")
        return cid

    @_locked
    def record_usage(self, actor, ingredient_id: int, day: date, quantity, unit: str | None = None,
                     source: str = "manual") -> int:
        actor = self._require(actor, "enter_data")
        ing = self._ingredient(ingredient_id)
        intake.validate_usage_date(day, self._now().date())
        qty = intake.normalize_quantity(quantity, unit or ing["unit"], ing["unit"])
        uid = self._insert_usage(actor, ing, day, qty, source)
        self._assess(ingredient_id, f"usage {uid}")
        return uid

    def _insert_usage(self, actor, ing, day, qty, source) -> int:
        with self.conn:
            if self.store.usage_on(ing["ingredient_id"], day):
                raise intake.ValidationError(
                    f"Usage for {day} is already recorded. Use a correction to change it.", "DUPLICATE")
            uid = self.store.add_usage(ing["ingredient_id"], day, qty, source, actor["user_id"], self._now_iso())
            self._audit(actor, "usage_recorded", "usage", uid,
                        after={"ingredient_id": ing["ingredient_id"], "date": day.isoformat(),
                               "quantity": qty, "source": source})
        return uid

    @_locked
    def import_usage_csv(self, actor, text: str, source_label: str = "file") -> dict:
        """CSV columns: ingredient, date (YYYY-MM-DD), quantity, unit (optional)."""
        actor = self._require(actor, "enter_data")
        reader = csv.DictReader(io.StringIO(text))
        cols = {(c or "").strip().lower() for c in (reader.fieldnames or [])}
        if not {"ingredient", "date", "quantity"} <= cols:
            raise intake.ValidationError("The file needs the columns: ingredient, date, quantity.", "BAD_FILE")
        imported, errors, touched = 0, [], set()
        for line_no, raw in enumerate(reader, start=2):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            try:
                ing = self.store.ingredient_by_name(row["ingredient"])
                if ing is None:
                    raise intake.ValidationError(f"unknown ingredient '{row['ingredient']}'", "UNKNOWN")
                try:
                    day = date.fromisoformat(row["date"])
                except ValueError:
                    raise intake.ValidationError("date must look like 2026-03-01", "BAD_DATE")
                intake.validate_usage_date(day, self._now().date())
                qty = intake.normalize_quantity(row["quantity"], row.get("unit") or ing["unit"], ing["unit"])
                self._insert_usage(actor, ing, day, qty, f"file:{source_label}")
                imported += 1
                touched.add(ing["ingredient_id"])
            except intake.ValidationError as exc:
                errors.append({"line": line_no, "error": str(exc)})
        for iid in sorted(touched):
            self._assess(iid, f"import {source_label}")
        return {"imported": imported, "errors": errors}

    @_locked
    def set_delivery(self, actor, ingredient_id: int, expected: date, supplier: str = "") -> int:
        actor = self._require(actor, "enter_data")
        self._ingredient(ingredient_id)
        intake.validate_delivery_date(expected, self._now().date())
        with self.conn:
            did = self.store.add_delivery(ingredient_id, expected, (supplier or "").strip()[:60],
                                          actor["user_id"], self._now_iso())
            self._audit(actor, "delivery_recorded", "delivery", did,
                        after={"ingredient_id": ingredient_id, "expected_date": expected.isoformat(),
                               "supplier": supplier})
        self._assess(ingredient_id, f"delivery {did}")
        return did

    @_locked
    def receive_delivery(self, actor, ingredient_id: int, delivery_id: int | None = None) -> None:
        actor = self._require(actor, "enter_data")
        opens = self.store.open_deliveries(ingredient_id)
        target = next((d for d in opens if delivery_id in (None, d["delivery_id"])), None)
        if target is None:
            raise intake.ValidationError("There is no open delivery to mark as received.", "NO_DELIVERY")
        with self.conn:
            self.store.mark_received(target["delivery_id"])
            self._audit(actor, "delivery_received", "delivery", target["delivery_id"],
                        after={"ingredient_id": ingredient_id})
            for a in self.store.alerts(OPEN_STATES, ingredient_id):
                self._close(a, "EXPIRED", "system:C8", "delivery received")
        self._assess(ingredient_id, "delivery received")

    # ------------------------------------------------------------------ corrections (FR-09)
    @_locked
    def correct_count(self, actor, count_id: int, new_quantity, unit: str | None = None) -> int:
        actor = self._require(actor, "correct")
        old = self.store.count(count_id)
        if old is None or old["superseded"]:
            raise intake.ValidationError("That count cannot be corrected.", "NOT_FOUND")
        ing = self._ingredient(old["ingredient_id"])
        qty = intake.normalize_quantity(new_quantity, unit or ing["unit"], ing["unit"])
        with self.conn:
            new_id = self.store.add_count(old["ingredient_id"], qty, ing["unit"], old["counted_at"],
                                          actor["user_id"], self._now_iso(), corrects=count_id)
            self.store.supersede_count(count_id)
            self._audit(actor, "count_corrected", "count", new_id,
                        before={"ingredient_id": old["ingredient_id"], "count_id": count_id, "quantity": old["quantity"]},
                        after={"ingredient_id": old["ingredient_id"], "count_id": new_id, "quantity": qty})
        self._assess(old["ingredient_id"], f"count corrected {count_id}->{new_id}")
        return new_id

    @_locked
    def correct_usage(self, actor, usage_id: int, new_quantity, unit: str | None = None) -> int:
        actor = self._require(actor, "correct")
        old = self.store.usage(usage_id)
        if old is None or old["superseded"]:
            raise intake.ValidationError("That usage record cannot be corrected.", "NOT_FOUND")
        ing = self._ingredient(old["ingredient_id"])
        qty = intake.normalize_quantity(new_quantity, unit or ing["unit"], ing["unit"])
        with self.conn:
            new_id = self.store.add_usage(old["ingredient_id"], old["date"], qty, old["source"] + "+corrected",
                                          actor["user_id"], self._now_iso(), corrects=usage_id)
            self.store.supersede_usage(usage_id)
            self._audit(actor, "usage_corrected", "usage", new_id,
                        before={"ingredient_id": old["ingredient_id"], "usage_id": usage_id, "quantity": old["quantity"]},
                        after={"ingredient_id": old["ingredient_id"], "usage_id": new_id, "quantity": qty})
        self._assess(old["ingredient_id"], f"usage corrected {usage_id}->{new_id}")
        return new_id

    @_locked
    def correct_delivery(self, actor, delivery_id: int, new_date: date, supplier: str | None = None) -> int:
        actor = self._require(actor, "correct")
        old = self.store.delivery(delivery_id)
        if old is None or old["superseded"] or old["received"]:
            raise intake.ValidationError("That delivery cannot be corrected.", "NOT_FOUND")
        intake.validate_delivery_date(new_date, self._now().date())
        with self.conn:
            new_id = self.store.add_delivery(old["ingredient_id"], new_date,
                                             old["supplier"] if supplier is None else supplier,
                                             actor["user_id"], self._now_iso(), corrects=delivery_id)
            self.store.supersede_delivery(delivery_id)
            self._audit(actor, "delivery_corrected", "delivery", new_id,
                        before={"ingredient_id": old["ingredient_id"], "delivery_id": delivery_id,
                                "expected_date": old["expected_date"].isoformat()},
                        after={"ingredient_id": old["ingredient_id"], "delivery_id": new_id,
                               "expected_date": new_date.isoformat()})
        self._assess(old["ingredient_id"], f"delivery corrected {delivery_id}->{new_id}")
        return new_id

    # ------------------------------------------------------------------ C3 -> C4 -> C5 -> C6 pipeline
    def _ingredient(self, ingredient_id: int) -> dict:
        ing = self.store.ingredient(ingredient_id)
        if ing is None:
            raise intake.ValidationError("Unknown ingredient.", "NOT_FOUND")
        return ing

    @_locked
    def assess(self, ingredient_id: int, trigger: str = "manual") -> dict:
        return self._assess(ingredient_id, trigger)

    @_locked
    def assess_all(self, trigger: str = "bulk") -> int:
        n = 0
        for ing in self.store.ingredients():
            self._assess(ing["ingredient_id"], trigger)
            n += 1
        return n

    def _assess(self, ingredient_id: int, trigger: str) -> dict:
        now = self._now()
        ing = self._ingredient(ingredient_id)
        rules_version, cfg = self._config()
        packet, reasons = evidence.build_packet(
            ing, self.store.current_count(ingredient_id), self.store.open_deliveries(ingredient_id),
            self.store.current_usage(ingredient_id), now, cfg, rules_version)
        new_alert_id = None
        with self.conn:
            if packet is None:                                                   # CP-1/CP-2: never guess
                if ing["status"] != "NEEDS_VERIFICATION" or ing["nv_reasons"] != reasons:
                    self.store.set_ingredient_status(ingredient_id, "NEEDS_VERIFICATION", reasons)
                    self._audit("system:C3", "needs_verification", "ingredient", ingredient_id,
                                before={"status": ing["status"]},
                                after={"ingredient_id": ingredient_id, "status": "NEEDS_VERIFICATION",
                                       "reasons": reasons, "trigger": trigger})
                return {"status": "NEEDS_VERIFICATION", "reasons": reasons}
            if ing["status"] != "ACTIVE":
                self.store.set_ingredient_status(ingredient_id, "ACTIVE", [])
                self._audit("system:C3", "verification_cleared", "ingredient", ingredient_id,
                            after={"ingredient_id": ingredient_id, "status": "ACTIVE"})
            existing = self.store.result_for_digest(ingredient_id, packet["input_digest"])
            if existing:
                result, is_new = existing, False
            else:
                pid = self.store.add_packet(ingredient_id, packet["built_at"], packet["input_digest"], rules_version, packet)
                body = engine.compute(packet, cfg)                               # C4, deterministic
                rid = self.store.add_result(pid, ingredient_id, self._now_iso(), body, rules_version)
                result, is_new = self.store.result(rid), True
                self._audit("system:C4", "assessment_computed", "result", rid,
                            after={"ingredient_id": ingredient_id, "packet_id": pid, "tier": body["tier"],
                                   "urgent": body["urgent"], "confidence": body["confidence"],
                                   "runway_expected": round(body["runway_expected"], 3), "trigger": trigger})
            if is_new:
                new_alert_id = self._handle_new_result(ing, result, packet, cfg)
        if new_alert_id and self.ai and self.ai_async:
            threading.Thread(target=self.improve_explanation, args=(new_alert_id,), daemon=True).start()
        elif new_alert_id and self.ai:
            self.improve_explanation(new_alert_id)
        return {"status": "ASSESSED", "tier": result["tier"], "result_id": result["result_id"],
                "alert_id": new_alert_id}

    def _handle_new_result(self, ing: dict, result: dict, packet: dict, cfg: RulesConfig) -> int | None:
        previous = self.store.alerts(OPEN_STATES, ing["ingredient_id"])
        new_id = None
        if result["tier"] in (SHORTAGE_LIKELY, AT_RISK):
            new_id = self._create_alert(ing, result, packet, cfg)
        for old in previous:
            self._close(old, "SUPERSEDED", "system:C4", "newer assessment", superseded_by=new_id)
        if new_id:
            self._notify_new_alert(new_id, ing, result)
        return new_id

    def _create_alert(self, ing: dict, result: dict, packet: dict, cfg: RulesConfig) -> int:
        """The only place an alert is created (CP-5). The template text is checked like any other text."""
        fields = explain.approved_fields(result["body"], ing["name"], ing["unit"],
                                         packet["delivery_ref"]["expected_date"])
        text = explain.template_text(fields)
        outcome = check_explanation(text, result["body"], ing["name"], packet["delivery_ref"]["expected_date"],
                                    cfg.explanation_max_chars)
        if not outcome.ok:                      # would be a programming error, never shown to a user
            raise RuntimeError(f"template explanation failed its own check: {outcome.failures}")
        eid = self.store.add_explanation(result["result_id"], text, "TEMPLATE", None, "PASSED", [], self._now_iso())
        aid = self.store.add_alert(result["result_id"], ing["ingredient_id"], result["urgent"], self._now_iso(), eid)
        self._audit("system:C6", "alert_created", "alert", aid,
                    after={"ingredient_id": ing["ingredient_id"], "result_id": result["result_id"],
                           "state": "AWAITING_REVIEW", "urgent": bool(result["urgent"])})
        return aid

    def _close(self, alert: dict, state: str, actor, reason: str, superseded_by: int | None = None) -> None:
        fields = {"state": state, "closed_at": self._now_iso()}
        if superseded_by:
            fields["superseded_by"] = superseded_by
        self.store.update_alert(alert["alert_id"], **fields)
        self._audit(actor, "alert_" + state.lower(), "alert", alert["alert_id"],
                    before={"ingredient_id": alert["ingredient_id"], "state": alert["state"]},
                    after={"ingredient_id": alert["ingredient_id"], "state": state, "reason": reason,
                           "superseded_by": superseded_by})

    # ------------------------------------------------------------------ C5 AI explanation (optional)
    def improve_explanation(self, alert_id: int) -> str:
        """Ask the AI service for a better wording; show it only if C6 passes it. Never raises."""
        if self.ai is None:
            return "disabled"
        with self._lock:
            alert = self.store.alert(alert_id)
            if alert is None or alert["state"] in CLOSED_STATES:
                return "skipped"
            result = self.store.result(alert["result_id"])
            packet = self.store.packet(result["packet_id"])["body"]
            ing = self.store.ingredient(alert["ingredient_id"])
            _, cfg = self._config()
            date_s = packet["delivery_ref"]["expected_date"]
            fields = explain.approved_fields(result["body"], ing["name"], ing["unit"], date_s)
            payload = explain.build_prompt(fields)
        try:                                                              # network call outside the lock
            text = self.ai.complete(explain.SYSTEM_PROMPT, payload, cfg.ai_timeout_seconds)
        except explain.AIUnavailable as exc:
            with self._lock, self.conn:
                self._ai_status = "unavailable"
                self._audit("system:C5", "ai_unavailable", "alert", alert_id,
                            after={"ingredient_id": ing["ingredient_id"], "error": str(exc)[:200]})
            return "unavailable"
        outcome = check_explanation(text, result["body"], ing["name"], date_s, cfg.explanation_max_chars)
        with self._lock, self.conn:
            self._ai_status = "ok"
            current = self.store.alert(alert_id)
            if not outcome.ok:
                self._audit("system:C6", "explanation_rejected", "alert", alert_id,
                            after={"ingredient_id": ing["ingredient_id"], "failures": outcome.failures,
                                   "draft": (text or "")[:300]})
                return "rejected"
            if current["state"] in CLOSED_STATES:
                return "skipped"
            eid = self.store.add_explanation(result["result_id"], text, "AI", explain.PROMPT_VERSION,
                                             "PASSED", [], self._now_iso())
            self.store.update_alert(alert_id, explanation_id=eid)
            self._audit("system:C6", "explanation_accepted", "alert", alert_id,
                        after={"ingredient_id": ing["ingredient_id"], "explanation_id": eid})
        return "accepted"

    # ------------------------------------------------------------------ C8 notifications and escalation
    def _send(self, user: dict, alert_id: int | None, kind: str, subject: str, body: str) -> None:
        now = self._now_iso()
        self.store.add_notification(alert_id, user["user_id"], "in_app", kind, subject, body, now, "delivered")
        try:
            self.email.send(user["email"], subject, body)
            self._email_status = "ok"
            self.store.add_notification(alert_id, user["user_id"], "email", kind, subject, body, now, "sent")
        except Exception as exc:                                           # NFR-12: in-app alert still exists
            self._email_status = "unavailable"
            self.store.add_notification(alert_id, user["user_id"], "email", kind, subject, body, now, "failed")
            self._audit("system:C8", "email_failed", "alert", alert_id or 0,
                        after={"to_user": user["user_id"], "error": str(exc)[:200]})

    def _notify_new_alert(self, alert_id: int, ing: dict, result: dict) -> None:
        b = result["body"]
        subject = f"{'URGENT: ' if result['urgent'] else ''}{ing['name']} may run short ({TIER_LABEL[result['tier']]})"
        body = (f"{ing['name']}: about {b['runway_expected']:.2f} service days of stock against "
                f"{b['days_to_delivery']} days to the next delivery. Open Ingredient Runway to review the evidence.")
        for u in self.store.users_with_role("Manager"):
            self._send(u, alert_id, "new_alert", subject, body)
        self._audit("system:C8", "notification_sent", "alert", alert_id,
                    after={"ingredient_id": ing["ingredient_id"], "kind": "new_alert"})

    @_locked
    def tick(self, now: datetime | None = None) -> dict:
        """Expire, escalate and remind. Run every minute by the web app; tests drive it with a fixed clock."""
        if now is not None and hasattr(self.clock, "set"):
            self.clock.set(now)
        _, cfg = self._config()
        now = self._now()
        out = {"expired": 0, "escalated": 0, "reminded": 0}
        with self.conn:
            for a in self.store.alerts(OPEN_STATES):
                packet = self.store.packet(self.store.result(a["result_id"])["packet_id"])["body"]
                dref = self.store.delivery(packet["delivery_ref"]["delivery_id"])
                if dref and (dref["received"] or now.date() > dref["expected_date"]):
                    self._close(a, "EXPIRED", "system:C8", "delivery received or date passed")
                    out["expired"] += 1
                    continue
                age = now - datetime.fromisoformat(a["created_at"])
                ing = self.store.ingredient(a["ingredient_id"])
                if a["state"] == "AWAITING_REVIEW" and a["urgent"] and age.total_seconds() >= cfg.escalation_minutes * 60:
                    self.store.update_alert(a["alert_id"], state="ESCALATED", escalated_at=self._now_iso())
                    self._audit("system:C8", "alert_escalated", "alert", a["alert_id"],
                                before={"ingredient_id": a["ingredient_id"], "state": "AWAITING_REVIEW"},
                                after={"ingredient_id": a["ingredient_id"], "state": "ESCALATED",
                                       "minutes_unreviewed": int(age.total_seconds() // 60)})
                    for u in self.store.users_with_role("Owner"):
                        self._send(u, a["alert_id"], "escalation",
                                   f"ESCALATED: {ing['name']} alert not reviewed",
                                   f"An urgent alert for {ing['name']} has not been reviewed for "
                                   f"{int(age.total_seconds() // 60)} minutes.")
                    out["escalated"] += 1
                elif (a["state"] == "AWAITING_REVIEW" and not a["urgent"] and a["reminded_at"] is None
                      and age.total_seconds() >= cfg.reminder_hours * 3600):
                    self.store.update_alert(a["alert_id"], reminded_at=self._now_iso())
                    for u in self.store.users_with_role("Manager"):
                        self._send(u, a["alert_id"], "reminder", f"Reminder: {ing['name']} alert awaiting review",
                                   f"The alert for {ing['name']} is still awaiting review.")
                    self._audit("system:C8", "reminder_sent", "alert", a["alert_id"],
                                after={"ingredient_id": a["ingredient_id"]})
                    out["reminded"] += 1
        return out

    # ------------------------------------------------------------------ C7 review actions (FR-08, FR-10)
    _TRANSITIONS = {"acknowledge": ({"AWAITING_REVIEW", "ESCALATED"}, "ACKNOWLEDGED"),
                    "handled": ({"AWAITING_REVIEW", "ACKNOWLEDGED", "ESCALATED"}, "HANDLED"),
                    "dismiss": ({"AWAITING_REVIEW", "ACKNOWLEDGED", "ESCALATED"}, "DISMISSED")}

    @_locked
    def review(self, actor, alert_id: int, action: str, reason: str = "") -> dict:
        actor = self._require(actor, "review")
        if action not in self._TRANSITIONS:
            raise InvalidTransition(f"unknown action '{action}'")
        alert = self.store.alert(alert_id)
        if alert is None:
            raise InvalidTransition("alert not found")
        allowed_from, target = self._TRANSITIONS[action]
        if alert["state"] not in allowed_from:
            raise InvalidTransition(f"cannot {action} an alert that is {alert['state']}")
        reason = (reason or "").strip()
        if action == "dismiss" and len(reason) < 3:
            raise intake.ValidationError("A reason is required to dismiss an alert.", "REASON_REQUIRED")
        with self.conn:
            rid = self.store.add_review(alert_id, actor["user_id"], action, reason, self._now_iso())
            fields = {"state": target}
            if target in CLOSED_STATES:
                fields["closed_at"] = self._now_iso()
            self.store.update_alert(alert_id, **fields)
            self._audit(actor, "alert_" + action, "alert", alert_id,
                        before={"ingredient_id": alert["ingredient_id"], "state": alert["state"]},
                        after={"ingredient_id": alert["ingredient_id"], "state": target, "reason": reason,
                               "review_id": rid})
        return self.store.alert(alert_id)

    def acknowledge(self, actor, alert_id): return self.review(actor, alert_id, "acknowledge")
    def dismiss(self, actor, alert_id, reason): return self.review(actor, alert_id, "dismiss", reason)
    def mark_handled(self, actor, alert_id, note=""): return self.review(actor, alert_id, "handled", note)

    # ------------------------------------------------------------------ reads for the workspace
    @_locked
    def board(self, actor) -> list[dict]:
        self._require(actor, "view")
        rows = []
        for ing in self.store.ingredients():
            row = {"ingredient_id": ing["ingredient_id"], "name": ing["name"], "unit": ing["unit"],
                   "status": "ACTIVE", "reasons": ing["nv_reasons"], "tier": None, "urgent": False,
                   "confidence": None, "runway": None, "days": None, "delivery": None,
                   "alert_id": None, "alert_state": None}
            oa = self.store.alerts(OPEN_STATES, ing["ingredient_id"])
            if oa:
                row["alert_id"], row["alert_state"] = oa[0]["alert_id"], oa[0]["state"]
            if ing["status"] == "NEEDS_VERIFICATION":
                row["status"] = "NEEDS_VERIFICATION"
                row["rank"] = (TIER_RANK["NEEDS_VERIFICATION"], 0.0)
            else:
                res = self.store.latest_result(ing["ingredient_id"])
                if res:
                    b = res["body"]
                    pk = self.store.packet(res["packet_id"])["body"]
                    row.update(tier=res["tier"], urgent=bool(res["urgent"]), confidence=res["confidence"],
                               runway=b["runway_expected"], days=b["days_to_delivery"],
                               delivery=pk["delivery_ref"]["expected_date"])
                    row["rank"] = (0 if res["urgent"] else TIER_RANK[res["tier"]], b["margin"])
                else:
                    row["rank"] = (5, 0.0)
            rows.append(row)
        return sorted(rows, key=lambda r: r["rank"])

    @_locked
    def alert_detail(self, actor, alert_id: int) -> dict:
        self._require(actor, "view")
        a = self.store.alert(alert_id)
        if a is None:
            raise KeyError(alert_id)
        res = self.store.result(a["result_id"])
        pk = self.store.packet(res["packet_id"])
        return {"alert": a, "ingredient": self.store.ingredient(a["ingredient_id"]), "result": res,
                "packet": pk["body"], "explanation": self.store.explanation(a["explanation_id"]),
                "reviews": self.store.reviews(alert_id)}

    @_locked
    def ingredient_detail(self, actor, ingredient_id: int) -> dict:
        self._require(actor, "view")
        ing = self._ingredient(ingredient_id)
        res = self.store.latest_result(ingredient_id)
        return {"ingredient": ing, "count": self.store.current_count(ingredient_id),
                "deliveries": self.store.open_deliveries(ingredient_id),
                "usage": self.store.current_usage(ingredient_id)[-14:], "result": res,
                "packet": self.store.packet(res["packet_id"])["body"] if res else None,
                "alerts": self.store.alerts(None, ingredient_id)}

    @_locked
    def list_alerts(self, actor, open_only: bool | None = None) -> list[dict]:
        self._require(actor, "view")
        states = OPEN_STATES if open_only is True else (CLOSED_STATES if open_only is False else None)
        out = []
        for a in self.store.alerts(states):
            ing = self.store.ingredient(a["ingredient_id"])
            out.append({**a, "name": ing["name"], "tier": self.store.result(a["result_id"])["tier"]})
        return out

    @_locked
    def history(self, actor, entity: str | None = None, entity_id=None, ingredient_id: int | None = None,
                limit: int = 300) -> list[dict]:
        self._require(actor, "view_audit")
        if ingredient_id is not None:                                     # FR-16: everything about one ingredient
            rows = self.conn.execute(
                "SELECT * FROM audit_events WHERE (entity='ingredient' AND entity_id=?) OR "
                "json_extract(COALESCE(after, before), '$.ingredient_id')=? ORDER BY event_id DESC LIMIT ?",
                (str(ingredient_id), ingredient_id, limit))
            return [dict(r) for r in rows]
        return self.store.audit(entity, entity_id, limit)

    @_locked
    def notifications(self, actor) -> list[dict]:
        self._require(actor, "view")
        return self.store.notifications_for(actor["user_id"])

    @_locked
    def verify_audit(self) -> tuple[bool, int | None]:
        return audit.verify_chain(self.conn)

    @_locked
    def config(self) -> tuple[str, RulesConfig]:
        return self._config()

    @_locked
    def update_config(self, actor, **changes) -> str:
        actor = self._require(actor, "configure")
        _, cur = self._config()
        new = cur.with_changes(**changes)
        with self.conn:
            ver = self.store.add_config_version(new, f"user:{actor['user_id']}", self._now_iso())
            self._audit(actor, "config_changed", "config", ver,
                        before=json.loads(cur.to_json()), after=json.loads(new.to_json()))
        return f"cfg-v{ver}"

    def status(self) -> dict:
        return {"ai": self._ai_status, "email": self._email_status}
