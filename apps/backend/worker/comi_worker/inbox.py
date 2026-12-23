"""In-app notifications (the bell in the app), fanned out from the outbox.

Change, usage, trial and billing events already land in the outbox in the
same transaction as the change that caused them. This task turns each one
into a notification per member who should see it, then marks the outbox row
``sent``: these rows are not emails, so no email sender ever handles them.
Works without an email provider; with one, usage and billing notices are also
emailed to the workspace's owners and admins (changes are in the weekly
brief)."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_core.models import Competitor, Membership, Notification, Organization, Outbox, User, Watch
from comi_worker import mail
from comi_worker.briefs import event_title

# Outbox topics handled here; everyone = every active member, else owners and admins.
TOPICS: dict[str, bool] = {
    "event.delivered": True,
    "usage.alert": False,
    "subscription.plan_changed": False,
    "billing.payment_failed": False,
    "billing.payment_recovered": False,
    "billing.subscription_canceled": False,
}
MANAGERS = ("owner", "admin")


@dataclass
class Note:
    kind: str
    title: str
    body: str | None
    link: str | None


def _uuid(value) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


def render(session: Session, topic: str, p: dict, org_id: uuid.UUID) -> Note | None:
    base = f"/orgs/{org_id}"
    if topic == "event.delivered":
        watch = session.get(Watch, _uuid(p.get("watch_id")))
        competitor = session.get(Competitor, watch.competitor_id) if watch else None
        name = competitor.name if competitor else "A competitor"
        title = event_title(p.get("event_type", ""), p.get("field_key", ""), p.get("old"), p.get("new"))
        return Note("change", f"{name}: {title}"[:300], None,
                    f"{base}/feed/{p['event_id']}" if p.get("event_id") else f"{base}/feed")
    if topic == "usage.alert":
        pct = p.get("threshold_pct")
        return Note("usage", f"Checks this cycle reached {pct}% of the plan",
                    f"{p.get('used')} of {p.get('limit')} checks used.", f"{base}/usage")
    if topic == "subscription.plan_changed":
        return Note("billing", "The workspace plan changed", None, f"{base}/billing")
    if topic == "billing.payment_failed":
        return Note("billing", "A payment failed",
                    "Update the payment method to keep checks running.", f"{base}/billing")
    if topic == "billing.payment_recovered":
        return Note("billing", "Payment received", "Checks run normally again.", f"{base}/billing")
    if topic == "billing.subscription_canceled":
        return Note("billing", "The subscription was canceled", None, f"{base}/billing")
    return None


def _email_managers(session: Session, org: Organization, row: Outbox, note: Note) -> None:
    email = mail.notice(org.name, note.title, note.body, note.link or f"/orgs/{org.id}")
    key = hashlib.sha256(row.dedup_key.encode()).hexdigest()[:32]
    for _m, user in mail.recipients(session, org.id, Membership.role.in_(MANAGERS)):
        mail.queue(session, f"notice.{row.topic}", f"notice:{key}:{user.id}", user.email, email)


def fan_out(session: Session, now: datetime, batch: int = 200) -> int:
    """Create notifications for due outbox rows; returns notifications created."""
    rows = session.execute(
        select(Outbox).where(Outbox.status == "pending", Outbox.topic.in_(TOPICS), Outbox.available_at <= now)
        .order_by(Outbox.created_at).limit(batch).with_for_update(skip_locked=True)
    ).scalars().all()
    created = 0
    for row in rows:
        row.status = "sent"
        row.attempts += 1
        org_id = _uuid(row.payload.get("org_id"))
        org = session.get(Organization, org_id) if org_id else None
        if org is None or org.status != "active":
            continue
        note = render(session, row.topic, row.payload, org.id)
        if note is None:
            continue
        where = [Membership.org_id == org.id, Membership.status == "active", User.status == "active"]
        if not TOPICS[row.topic]:
            where.append(Membership.role.in_(MANAGERS))
        user_ids = session.scalars(
            select(Membership.user_id).join(User, User.id == Membership.user_id).where(*where)).all()
        for user_id in user_ids:
            created += session.execute(
                insert(Notification).values(
                    id=uuid.uuid4(), org_id=org.id, user_id=user_id, kind=note.kind, title=note.title,
                    body=note.body, link=note.link, dedup_key=row.dedup_key[:200], created_at=now)
                .on_conflict_do_nothing(constraint="uq_notifications_user_dedup")
                .returning(Notification.id)
            ).scalar_one_or_none() is not None
        if not TOPICS[row.topic]:
            _email_managers(session, org, row, note)
    return created
