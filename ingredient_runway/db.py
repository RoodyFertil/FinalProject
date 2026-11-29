"""C2 Inventory Record Store: schema plus the database-level write rules (CP-8).

The triggers make the audit log, evidence packets, runway results, explanations and review
records append-only, and make closed alerts read-only, even if application code is wrong.
"""
from __future__ import annotations

import sqlite3

CLOSED_STATES = ("HANDLED", "DISMISSED", "SUPERSEDED", "EXPIRED")
OPEN_STATES = ("AWAITING_REVIEW", "ACKNOWLEDGED", "ESCALATED")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  role TEXT NOT NULL CHECK(role IN ('Staff','Manager','Owner')), password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ingredients(
  ingredient_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, unit TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE','NEEDS_VERIFICATION')),
  nv_reasons TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS counts(
  count_id INTEGER PRIMARY KEY, ingredient_id INTEGER NOT NULL REFERENCES ingredients,
  quantity REAL NOT NULL, unit TEXT NOT NULL, counted_at TEXT NOT NULL,
  entered_by INTEGER NOT NULL REFERENCES users, entered_at TEXT NOT NULL,
  corrects INTEGER REFERENCES counts, superseded INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS deliveries(
  delivery_id INTEGER PRIMARY KEY, ingredient_id INTEGER NOT NULL REFERENCES ingredients,
  expected_date TEXT NOT NULL, supplier TEXT NOT NULL DEFAULT '',
  received INTEGER NOT NULL DEFAULT 0, entered_by INTEGER NOT NULL REFERENCES users,
  entered_at TEXT NOT NULL, corrects INTEGER REFERENCES deliveries, superseded INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS usage_records(
  usage_id INTEGER PRIMARY KEY, ingredient_id INTEGER NOT NULL REFERENCES ingredients,
  date TEXT NOT NULL, quantity REAL NOT NULL, source TEXT NOT NULL,
  entered_by INTEGER NOT NULL REFERENCES users, entered_at TEXT NOT NULL,
  corrects INTEGER REFERENCES usage_records, superseded INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_usage ON usage_records(ingredient_id, date);
CREATE TABLE IF NOT EXISTS evidence_packets(
  packet_id INTEGER PRIMARY KEY, ingredient_id INTEGER NOT NULL REFERENCES ingredients,
  built_at TEXT NOT NULL, input_digest TEXT NOT NULL, rules_version TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runway_results(
  result_id INTEGER PRIMARY KEY, packet_id INTEGER NOT NULL REFERENCES evidence_packets,
  ingredient_id INTEGER NOT NULL REFERENCES ingredients, computed_at TEXT NOT NULL,
  tier TEXT NOT NULL, urgent INTEGER NOT NULL, confidence TEXT NOT NULL,
  rules_version TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS explanations(
  explanation_id INTEGER PRIMARY KEY, result_id INTEGER NOT NULL REFERENCES runway_results,
  text TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN ('AI','TEMPLATE')),
  prompt_version TEXT, check_status TEXT NOT NULL, check_failures TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts(
  alert_id INTEGER PRIMARY KEY, result_id INTEGER NOT NULL REFERENCES runway_results,
  ingredient_id INTEGER NOT NULL REFERENCES ingredients,
  state TEXT NOT NULL CHECK(state IN ('AWAITING_REVIEW','ACKNOWLEDGED','ESCALATED','HANDLED','DISMISSED','SUPERSEDED','EXPIRED')),
  urgent INTEGER NOT NULL, created_at TEXT NOT NULL, explanation_id INTEGER REFERENCES explanations,
  superseded_by INTEGER REFERENCES alerts, reminded_at TEXT, escalated_at TEXT, closed_at TEXT);
CREATE TABLE IF NOT EXISTS review_records(
  review_id INTEGER PRIMARY KEY, alert_id INTEGER NOT NULL REFERENCES alerts,
  actor_id INTEGER NOT NULL REFERENCES users, action TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications(
  notification_id INTEGER PRIMARY KEY, alert_id INTEGER REFERENCES alerts,
  recipient_user_id INTEGER REFERENCES users, channel TEXT NOT NULL, kind TEXT NOT NULL,
  subject TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL, status TEXT NOT NULL,
  read_at TEXT);
CREATE TABLE IF NOT EXISTS config_versions(
  version INTEGER PRIMARY KEY, body TEXT NOT NULL, changed_by TEXT NOT NULL, changed_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_events(
  event_id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  entity TEXT NOT NULL, entity_id TEXT NOT NULL, before TEXT, after TEXT,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
"""


def _append_only(table: str) -> str:
    return (
        f"CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table} "
        f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;\n"
        f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} "
        f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;\n"
    )


def _no_delete(table: str) -> str:
    return (f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table}: records are corrected, never deleted'); END;\n")


TRIGGERS = (
    "".join(_append_only(t) for t in
            ("audit_events", "evidence_packets", "runway_results", "explanations",
             "review_records", "config_versions"))
    + "".join(_no_delete(t) for t in ("counts", "deliveries", "usage_records", "alerts", "ingredients"))
    + "CREATE TRIGGER IF NOT EXISTS alerts_closed_readonly BEFORE UPDATE ON alerts "
      "WHEN OLD.state IN ('HANDLED','DISMISSED','SUPERSEDED','EXPIRED') "
      "BEGIN SELECT RAISE(ABORT, 'closed alerts are read-only'); END;\n"
)


def connect(path: str = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    conn.executescript(TRIGGERS)
    conn.commit()
    return conn
