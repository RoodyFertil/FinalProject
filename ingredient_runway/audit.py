"""C9 Audit & Traceability Log (CP-9): append-only, hash-chained so tampering is evident."""
from __future__ import annotations

import hashlib
import json
import sqlite3


def _canon(value) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True, default=str)


def log(conn: sqlite3.Connection, at: str, actor: str, action: str, entity: str,
        entity_id, before=None, after=None) -> int:
    row = conn.execute("SELECT hash FROM audit_events ORDER BY event_id DESC LIMIT 1").fetchone()
    prev = row["hash"] if row else ""
    b, a = _canon(before), _canon(after)
    digest = hashlib.sha256("|".join([prev, at, actor, action, entity, str(entity_id), b or "", a or ""])
                            .encode()).hexdigest()
    cur = conn.execute(
        "INSERT INTO audit_events(at,actor,action,entity,entity_id,before,after,prev_hash,hash)"
        " VALUES(?,?,?,?,?,?,?,?,?)", (at, actor, action, entity, str(entity_id), b, a, prev, digest))
    return cur.lastrowid


def verify_chain(conn: sqlite3.Connection) -> tuple[bool, int | None]:
    """Recompute every hash. Returns (ok, first_bad_event_id)."""
    prev = ""
    for r in conn.execute("SELECT * FROM audit_events ORDER BY event_id"):
        expect = hashlib.sha256("|".join([prev, r["at"], r["actor"], r["action"], r["entity"],
                                          str(r["entity_id"]), r["before"] or "", r["after"] or ""])
                                .encode()).hexdigest()
        if r["prev_hash"] != prev or r["hash"] != expect:
            return False, r["event_id"]
        prev = r["hash"]
    return True, None
