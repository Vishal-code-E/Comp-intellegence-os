"""Outbox delivery (verification and invite emails, weekly briefs, trial
notices, change, usage and billing alerts, contact messages).

Weekly briefs and trial notices are complete emails: their payload is
``{"to", "subject", "text", "html", ...}`` (see mail.py), so a provider's
sender passes those four fields on and needs no templates for them.

Rows are written in the same transaction as the business change, then the
relay hands them to a sender. A failed send is retried with exponential
backoff; after COMI_OUTBOX_MAX_ATTEMPTS the row is marked ``dead`` for an
operator to inspect. With COMI_OUTBOX_SENDER=none the relay does nothing, so
messages stay ``pending`` and are delivered once a provider is configured,
instead of being marked sent and lost.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_core.models import Outbox
from comi_core.settings import Settings

log = logging.getLogger(__name__)


class Sender(Protocol):
    def send(self, topic: str, payload: dict) -> None:
        """Deliver one message or raise; must be safe to call again for the same row."""


class LogSender:
    """Development only: logs the message and treats it as delivered."""

    def send(self, topic: str, payload: dict) -> None:
        if "subject" in payload:
            log.info("outbox %s\nTo: %s\nSubject: %s\n\n%s", topic, payload["to"], payload["subject"],
                     payload["text"])
            return
        log.info("outbox %s %s", topic, payload)


def get_sender(settings: Settings) -> Sender | None:
    name = settings.outbox_sender.strip().lower()
    if name == "log":
        return LogSender()
    if name in ("", "none"):
        return None
    raise ValueError(f"unknown COMI_OUTBOX_SENDER {settings.outbox_sender!r}")


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(6 * 3600, 30 * 2 ** max(0, attempts - 1)))


def relay(session: Session, sender: Sender | None, now: datetime, *, batch: int = 100,
          max_attempts: int = 8) -> int:
    """Deliver due pending rows; returns how many were sent."""
    if sender is None:
        return 0
    rows = session.execute(
        # Only complete emails (payload has "to"). Change, usage and billing
        # events become in-app notifications instead (inbox.py).
        select(Outbox).where(Outbox.status == "pending", Outbox.available_at <= now,
                             Outbox.payload.has_key("to"))
        .order_by(Outbox.available_at, Outbox.created_at).limit(batch).with_for_update(skip_locked=True)
    ).scalars().all()
    sent = 0
    for row in rows:
        row.attempts += 1
        try:
            sender.send(row.topic, row.payload)
        except Exception as exc:  # noqa: BLE001 - one bad message must not stop the batch
            if row.attempts >= max_attempts:
                row.status = "dead"
                log.error("outbox %s %s dead after %d attempts: %s", row.topic, row.id, row.attempts, exc)
            else:
                row.available_at = now + backoff(row.attempts)
                log.warning("outbox %s %s attempt %d failed: %s", row.topic, row.id, row.attempts, exc)
            continue
        row.status = "sent"
        sent += 1
    return sent
