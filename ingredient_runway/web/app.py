"""C7 Human Review Workspace: a small server-rendered Flask app. Every write goes through RunwayService."""
from __future__ import annotations

import os
import secrets
import threading
import time
from datetime import date, datetime

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

from .. import demo as demo_mod, explain
from ..engine import TIER_LABEL
from ..intake import ValidationError
from ..permissions import PermissionDenied, can
from ..services import InvalidTransition, RunwayService
from ..units import UnitError

STATE_LABEL = {"AWAITING_REVIEW": "Awaiting review", "ACKNOWLEDGED": "Acknowledged", "ESCALATED": "Escalated",
               "HANDLED": "Handled", "DISMISSED": "Dismissed", "SUPERSEDED": "Superseded", "EXPIRED": "Expired"}
NV_TEXT = {"NO_COUNT": "No count has been entered.", "STALE_COUNT": "The latest count is more than 24 hours old.",
           "UNIT_MISMATCH": "The count unit does not match the ingredient unit.",
           "NO_DELIVERY": "No upcoming delivery date is recorded.",
           "DELIVERY_PASSED": "The recorded delivery date has passed; enter the next one.",
           "SHORT_HISTORY": "Fewer than 14 days of usage history."}


def create_app(db_path: str = "runway.db", demo: bool = False, service: RunwayService | None = None,
               start_ticker: bool = False) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("RUNWAY_SECRET") or secrets.token_hex(16)
    svc = service or RunwayService(db_path, ai=explain.provider_from_env(), ai_async=True)
    if demo and not svc.store.users_with_role("Manager"):
        demo_mod.seed(svc)
    app.extensions["svc"] = svc

    def current_user():
        uid = session.get("uid")
        return svc.store.user(uid) if uid else None

    @app.before_request
    def gate():
        if request.method == "POST":                      # CSRF: every POST must carry the session's token
            sent = request.form.get("_csrf", "")
            if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
                abort(400, "Missing or wrong form token. Reload the page and try again.")
        if request.endpoint in ("login", "static"):
            return None
        if current_user() is None:
            return redirect(url_for("login"))
        return None

    @app.context_processor
    def ctx():
        u = current_user()
        session.setdefault("csrf", secrets.token_hex(16))
        return {"csrf": session["csrf"], "user": u, "can": (lambda a: bool(u and can(u["role"], a))), "tier_label": TIER_LABEL,
                "state_label": STATE_LABEL, "nv_text": NV_TEXT, "status": svc.status()}

    @app.errorhandler(PermissionDenied)
    def denied(_):
        return render_template("message.html", title="Not permitted",
                               message="Your role does not allow that action. The attempt was logged."), 403

    def guarded(fn):
        """Turn domain errors into a friendly flash message without losing the form."""
        def inner(*a, **kw):
            try:
                return fn(*a, **kw)
            except (ValidationError, InvalidTransition, UnitError) as exc:
                flash(str(exc), "error")
                return redirect(request.referrer or url_for("board"))
        inner.__name__ = fn.__name__
        return inner

    def num(name):
        return request.form.get(name, "").strip()

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            u = svc.authenticate(num("email"), request.form.get("password", ""))
            if u:
                session.clear()
                session["uid"] = u["user_id"]
                return redirect(url_for("board"))
            flash("Email or password is not right.", "error")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/")
    def board():
        return render_template("board.html", rows=svc.board(current_user()))

    @app.route("/ingredient/<int:iid>")
    def ingredient(iid):
        try:
            return render_template("ingredient.html", d=svc.ingredient_detail(current_user(), iid))
        except ValidationError:
            abort(404)

    @app.route("/alert/<int:aid>")
    def alert(aid):
        try:
            return render_template("alert.html", d=svc.alert_detail(current_user(), aid))
        except KeyError:
            abort(404)

    @app.post("/alert/<int:aid>/<action>")
    @guarded
    def review(aid, action):
        svc.review(current_user(), aid, action, request.form.get("reason", ""))
        flash("Recorded.", "ok")
        return redirect(url_for("alert", aid=aid))

    @app.route("/alerts")
    def alerts():
        return render_template("alerts.html", rows=svc.list_alerts(current_user()))

    @app.route("/enter")
    def enter():
        return render_template("enter.html", ingredients=svc.store.ingredients())

    @app.post("/enter/ingredient")
    @guarded
    def add_ingredient():
        svc.add_ingredient(current_user(), num("name"), num("unit"))
        flash("Ingredient added. Enter a count, a delivery date and 14+ days of usage to get a runway.", "ok")
        return redirect(url_for("enter"))

    @app.post("/enter/count")
    @guarded
    def add_count():
        svc.record_count(current_user(), int(num("ingredient_id")), num("quantity"), num("unit") or None)
        flash("Count recorded.", "ok")
        return redirect(url_for("ingredient", iid=int(num("ingredient_id"))))

    @app.post("/enter/usage")
    @guarded
    def add_usage():
        svc.record_usage(current_user(), int(num("ingredient_id")), _date(num("date")), num("quantity"), num("unit") or None)
        flash("Usage recorded.", "ok")
        return redirect(url_for("ingredient", iid=int(num("ingredient_id"))))

    @app.post("/enter/delivery")
    @guarded
    def add_delivery():
        svc.set_delivery(current_user(), int(num("ingredient_id")), _date(num("date")), num("supplier"))
        flash("Delivery recorded.", "ok")
        return redirect(url_for("ingredient", iid=int(num("ingredient_id"))))

    @app.post("/enter/received")
    @guarded
    def received():
        svc.receive_delivery(current_user(), int(num("ingredient_id")))
        flash("Delivery marked received; open alerts for it were closed.", "ok")
        return redirect(url_for("ingredient", iid=int(num("ingredient_id"))))

    @app.post("/enter/csv")
    @guarded
    def upload_csv():
        f = request.files.get("file")
        if not f:
            raise ValidationError("Choose a CSV file first.", "BAD_FILE")
        try:
            text = f.read(1_000_000).decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValidationError("The file must be UTF-8 text.", "BAD_FILE")
        r = svc.import_usage_csv(current_user(), text, f.filename or "upload")
        flash(f"Imported {r['imported']} rows; {len(r['errors'])} rows rejected."
              + "".join(f" Line {e['line']}: {e['error']}" for e in r["errors"][:5]), "ok" if not r["errors"] else "error")
        return redirect(url_for("enter"))

    @app.post("/correct/<kind>/<int:rid>")
    @guarded
    def correct(kind, rid):
        u = current_user()
        if kind == "count":
            svc.correct_count(u, rid, num("quantity"))
        elif kind == "usage":
            svc.correct_usage(u, rid, num("quantity"))
        elif kind == "delivery":
            svc.correct_delivery(u, rid, _date(num("date")))
        else:
            abort(404)
        flash("Correction recorded; the original is kept in the history.", "ok")
        return redirect(request.referrer or url_for("board"))

    @app.route("/history")
    def history():
        iid = request.args.get("ingredient_id", type=int)
        rows = svc.history(current_user(), ingredient_id=iid)
        ok, bad = svc.verify_audit()
        return render_template("history.html", rows=rows, chain_ok=ok, bad=bad, iid=iid)

    @app.route("/notifications")
    def notifications():
        return render_template("notifications.html", rows=svc.notifications(current_user()))

    @app.route("/settings", methods=["GET", "POST"])
    def settings():
        u = current_user()
        if request.method == "POST":
            try:
                changes = {k: type(getattr(svc.config()[1], k))(v) for k, v in request.form.items()
                           if k in ("freshness_hours", "escalation_minutes", "reminder_hours", "high_factor", "urgent_runway")
                           and v.strip()}
                ver = svc.update_config(u, **changes)
                flash(f"Saved as {ver}. Existing results are unchanged; new assessments use the new version.", "ok")
            except (ValueError, TypeError) as exc:
                flash(f"Not saved: {exc}", "error")
            return redirect(url_for("settings"))
        if not can(u["role"], "configure"):
            raise PermissionDenied("configure")
        ver, cfg = svc.config()
        return render_template("settings.html", ver=ver, cfg=cfg)

    @app.post("/admin/assess-all")
    def assess_all():
        if not can(current_user()["role"], "correct"):
            raise PermissionDenied("assess")
        svc.assess_all("manual refresh")
        return redirect(url_for("board"))

    if start_ticker:
        def loop():
            while True:
                time.sleep(60)
                try:
                    svc.tick()
                except Exception:      # a failed tick must not kill the thread; the next one retries
                    pass
        threading.Thread(target=loop, daemon=True).start()
    return app


def _date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise ValidationError("Dates look like 2026-03-01.", "BAD_DATE")
