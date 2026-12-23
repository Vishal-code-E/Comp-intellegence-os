"""Retention: delete rows nothing reads once they expire or complete, so the
hot tables (sessions are read on every request) stay small. Evidence,
observations, audit logs, ledgers and billing records are never pruned here;
only the stored bodies of handled payment webhooks are cleared (they contain
billing names and emails)."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, null, or_, update
from sqlalchemy.orm import Session

from comi_core.models import AuthSession, BillingEvent, DiscoveryJob, IdempotencyKey, Notification, Outbox
from comi_core.settings import Settings


def prune(session: Session, now: datetime, s: Settings) -> dict[str, int]:
    counts: dict[str, int] = {}

    def run(name: str, stmt) -> None:
        counts[name] = session.execute(stmt).rowcount or 0

    cutoff = now - timedelta(days=s.retention_sessions_days)
    run("auth_sessions", delete(AuthSession).where(
        or_(AuthSession.expires_at < cutoff, AuthSession.revoked_at < cutoff)))
    run("idempotency_keys", delete(IdempotencyKey).where(
        IdempotencyKey.created_at < now - timedelta(days=s.retention_idempotency_days)))
    run("outbox", delete(Outbox).where(
        Outbox.status == "sent", Outbox.created_at < now - timedelta(days=s.retention_outbox_sent_days)))
    run("discovery_jobs", delete(DiscoveryJob).where(
        DiscoveryJob.status.in_(("succeeded", "failed")),
        DiscoveryJob.created_at < now - timedelta(days=s.retention_discovery_jobs_days)))
    run("billing_payloads", update(BillingEvent).where(
        BillingEvent.status.in_(("processed", "ignored")), BillingEvent.payload.is_not(None),
        BillingEvent.received_at < now - timedelta(days=s.retention_billing_payload_days)).values(payload=null()))
    run("notifications", delete(Notification).where(
        Notification.read_at.is_not(None),
        Notification.created_at < now - timedelta(days=s.retention_notifications_read_days)))
    return counts
