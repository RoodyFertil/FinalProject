"""C8 Notification & Escalation (CP-7): senders. Email is a stub that writes to an outbox folder."""
from __future__ import annotations

import os
from datetime import datetime


class EmailUnavailable(Exception):
    pass


class OutboxEmailSender:
    """Writes each email as a text file. Replace with SMTP for a real deployment."""

    def __init__(self, directory: str | None = None):
        self.directory = directory
        self.sent: list[dict] = []

    def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append({"to": to, "subject": subject, "body": body})
        if self.directory:
            os.makedirs(self.directory, exist_ok=True)
            name = f"{datetime.now():%Y%m%d-%H%M%S-%f}-{to.replace('@', '_at_')}.txt"
            with open(os.path.join(self.directory, name), "w", encoding="utf-8") as fh:
                fh.write(f"To: {to}\nSubject: {subject}\n\n{body}\n")


class FailingEmailSender:
    """Test double: the email service is down."""

    def send(self, to: str, subject: str, body: str) -> None:
        raise EmailUnavailable("email service unavailable")
