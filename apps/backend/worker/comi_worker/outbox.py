"""Outbox delivery: account, invite, trial, alert and weekly brief emails, and
messages for the team.

Rows are written in the same transaction as the business change, then the
relay hands them to a sender. Two kinds are delivered:

- complete emails: the payload has ``to``, ``subject``, ``text`` and ``html``
  (see mail.py);
- messages for the team (team_mail.TOPICS), which are rendered here and sent
  to COMI_TEAM_EMAIL. Without that address they stay ``pending``.

Everything else (changes, usage and billing events) belongs to inbox.py.

A failed send is retried with exponential backoff; after
COMI_OUTBOX_MAX_ATTEMPTS the row is marked ``dead`` for an operator to
inspect. With COMI_OUTBOX_SENDER=none the relay does nothing, so messages stay
``pending`` and are delivered once a provider is configured, instead of being
marked sent and lost.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Protocol

import httpx
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from comi_core.models import Outbox
from comi_core.production import sender_problems
from comi_core.settings import Settings

log = logging.getLogger(__name__)

SEND_TIMEOUT_S = 15
# A provider that is down fails every message: stop early, so the rest of the
# batch does not use up its attempts (or the worker's time) on it.
MAX_CONSECUTIVE_FAILURES = 3
RESEND_URL = "https://api.resend.com/emails"


class SendError(RuntimeError):
    """The provider refused a message. Safe to log: no address or content."""


class Sender(Protocol):
    def send(self, topic: str, payload: dict) -> None:
        """Deliver one email or raise. ``payload["message_id"]`` is the same on
        every attempt for a row, so a provider can drop duplicates."""


class LogSender:
    """Development only: logs the message and treats it as delivered."""

    def send(self, topic: str, payload: dict) -> None:
        if "subject" in payload:
            log.info("outbox %s\nTo: %s\nSubject: %s\n\n%s", topic, payload["to"], payload["subject"],
                     payload["text"])
            return
        log.info("outbox %s %s", topic, payload)


def _one_line(value: str) -> str:
    return " ".join(value.split())


class SmtpSender:
    """Any provider's SMTP server."""

    def __init__(self, s: Settings) -> None:
        self.s = s

    def message(self, payload: dict) -> EmailMessage:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = self.s.email_from, payload["to"], _one_line(payload["subject"])
        reply_to = payload.get("reply_to") or self.s.email_reply_to
        if reply_to:
            m["Reply-To"] = reply_to
        if payload.get("message_id"):
            m["Message-ID"] = f"<{payload['message_id']}@{parseaddr(self.s.email_from)[1].rpartition('@')[2]}>"
        m["Auto-Submitted"] = "auto-generated"
        m.set_content(payload["text"])
        m.add_alternative(payload["html"], subtype="html")
        return m

    def _connect(self) -> smtplib.SMTP:
        s = self.s
        if s.smtp_security == "tls":
            return smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=SEND_TIMEOUT_S,
                                    context=ssl.create_default_context())
        return smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=SEND_TIMEOUT_S)

    def send(self, topic: str, payload: dict) -> None:
        message = self.message(payload)
        try:
            with self._connect() as smtp:
                if self.s.smtp_security == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
                if self.s.smtp_username:
                    smtp.login(self.s.smtp_username, self.s.smtp_password)
                smtp.send_message(message)
        except smtplib.SMTPRecipientsRefused as exc:  # its text holds the address
            codes = sorted({code for code, _ in exc.recipients.values()})
            raise SendError(f"recipient refused {codes}") from None
        except smtplib.SMTPResponseException as exc:
            raise SendError(f"{type(exc).__name__} {exc.smtp_code}") from None


class ResendSender:
    """Resend over HTTPS, for hosts that block outgoing SMTP."""

    def __init__(self, s: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.s, self.transport = s, transport

    def send(self, topic: str, payload: dict) -> None:
        body = {"from": self.s.email_from, "to": [payload["to"]], "subject": _one_line(payload["subject"]),
                "text": payload["text"], "html": payload["html"]}
        reply_to = payload.get("reply_to") or self.s.email_reply_to
        if reply_to:
            body["reply_to"] = reply_to
        headers = {"Authorization": f"Bearer {self.s.resend_api_key}"}
        if payload.get("message_id"):
            headers["Idempotency-Key"] = payload["message_id"]
        with httpx.Client(timeout=SEND_TIMEOUT_S, transport=self.transport, trust_env=False) as client:
            r = client.post(RESEND_URL, json=body, headers=headers)
        if r.is_success:
            return
        try:
            reason = str(r.json().get("name", ""))[:80]
        except (ValueError, AttributeError):
            reason = ""
        raise SendError(f"resend answered {r.status_code} {reason}".rstrip())


def get_sender(settings: Settings) -> Sender | None:
    name = settings.outbox_sender.strip().lower()
    if name in ("", "none"):
        return None
    if name == "log":
        return LogSender()
    problems = sender_problems(settings)
    if problems:
        raise ValueError("; ".join(problems))
    return SmtpSender(settings) if name == "smtp" else ResendSender(settings)


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(6 * 3600, 30 * 2 ** max(0, attempts - 1)))


def relay(session: Session, sender: Sender | None, now: datetime, *, batch: int = 100,
          max_attempts: int = 8, team_email: str = "") -> int:
    """Deliver due pending emails; returns how many were sent. Each row is
    locked, sent and committed by itself: a crash can repeat at most the one
    message in flight, and two relays never send the same row."""
    from comi_worker import team_mail  # imports mail.py, which imports this module

    if sender is None:
        return 0
    deliverable = Outbox.payload.has_key("to")
    if team_email:
        deliverable = or_(deliverable, Outbox.topic.in_(team_mail.TOPICS))
    due = and_(Outbox.status == "pending", Outbox.available_at <= now, deliverable)
    ids = session.scalars(select(Outbox.id).where(due).order_by(Outbox.available_at, Outbox.created_at)
                          .limit(batch)).all()
    sent = failures = 0
    for row_id in ids:
        row = session.execute(select(Outbox).where(Outbox.id == row_id, due).with_for_update(skip_locked=True)
                              .execution_options(populate_existing=True)).scalar_one_or_none()
        if row is None:  # another relay has it, or it is done
            continue
        row.attempts += 1
        try:
            payload = row.payload if "to" in row.payload else \
                {"to": team_email, **team_mail.render(session, row.topic, row.payload)}
            sender.send(row.topic, {**payload, "message_id": str(row.id)})
        except Exception as exc:  # noqa: BLE001 - one bad message must not stop the batch
            failures += 1
            if row.attempts >= max_attempts:
                row.status = "dead"
                log.error("outbox %s %s dead after %d attempts: %s", row.topic, row.id, row.attempts, exc)
            else:
                row.available_at = now + backoff(row.attempts)
                log.warning("outbox %s %s attempt %d failed: %s", row.topic, row.id, row.attempts, exc)
            session.commit()
            if failures >= MAX_CONSECUTIVE_FAILURES:
                log.warning("outbox relay stopped after %d failures in a row", failures)
                break
            continue
        row.status = "sent"
        session.commit()
        sent, failures = sent + 1, 0
    return sent
