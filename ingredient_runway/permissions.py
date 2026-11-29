"""Authorization matrix from Section 7.7 of the report."""
from __future__ import annotations

ROLES = ("Staff", "Manager", "Owner")

_ALLOWED = {
    "view": {"Staff", "Manager", "Owner"},
    "enter_data": {"Staff", "Manager", "Owner"},
    "correct": {"Manager", "Owner"},
    "review": {"Manager", "Owner"},
    "view_audit": {"Manager", "Owner"},
    "configure": {"Manager", "Owner"},
    "receive_escalation": {"Owner"},
}


class PermissionDenied(Exception):
    pass


def can(role: str, action: str) -> bool:
    return role in _ALLOWED.get(action, set())
