"""Personal data export: everything stored about one person, as JSON.

Workspace content (competitors, watches, changes) belongs to the workspace,
not the person, so it is left out except for what the person saved or was
notified about, and only in workspaces they still belong to. Data matched by
email address is included only once the address is verified: somebody who
signs up with another person's address must not receive that person's data."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from comi_contracts.account import AccountExport
from comi_core.models import (
    AuditLog, AuthSession, ChangeEvent, Competitor, Delivery, Invitation, Membership, Notification, Organization,
    Outbox, SavedEvent, User, UserIdentity, Watch, utcnow,
)
from comi_worker.briefs import event_title

MAX_AUDIT_EVENTS = 10_000


def build(db: Session, user: User) -> AccountExport:
    verified = user.email_verified_at is not None
    memberships = db.execute(
        select(Membership, Organization).join(Organization, Organization.id == Membership.org_id)
        .where(Membership.user_id == user.id).order_by(Membership.created_at)).all()
    current = [o.id for m, o in memberships if m.status == "active" and o.status == "active"]
    identities = db.scalars(select(UserIdentity).where(UserIdentity.user_id == user.id)
                            .order_by(UserIdentity.created_at)).all()
    sessions = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id)
                          .order_by(AuthSession.created_at.desc())).all()
    invitations = db.execute(
        select(Invitation, Organization.name).join(Organization, Organization.id == Invitation.org_id)
        .where(Invitation.email == user.email).order_by(Invitation.created_at)).all() if verified else []
    saved = db.execute(
        select(SavedEvent, Organization, Competitor.name, ChangeEvent)
        .join(Organization, Organization.id == SavedEvent.org_id)
        .join(Delivery, Delivery.id == SavedEvent.delivery_id)
        .join(ChangeEvent, ChangeEvent.id == Delivery.event_id)
        .join(Watch, Watch.id == Delivery.watch_id)
        .join(Competitor, Competitor.id == Watch.competitor_id)
        .where(SavedEvent.user_id == user.id, SavedEvent.org_id.in_(current))
        .order_by(SavedEvent.created_at)).all()
    notifications = db.scalars(select(Notification).where(
        Notification.user_id == user.id, Notification.org_id.in_(current)).order_by(Notification.created_at)).all()
    sent_by_them = [Outbox.payload["user_id"].astext == str(user.id)]
    if verified:
        sent_by_them.append(Outbox.payload["email"].astext == user.email)
    messages = db.scalars(select(Outbox).where(Outbox.topic == "support.contact", or_(*sent_by_them))
                          .order_by(Outbox.created_at)).all()
    mine = AuditLog.actor_user_id == user.id
    events = db.scalars(select(AuditLog).where(mine).order_by(AuditLog.created_at.desc()).limit(MAX_AUDIT_EVENTS)).all()
    total = db.execute(select(func.count()).select_from(AuditLog).where(mine)).scalar_one()
    return AccountExport(
        exported_at=utcnow(),
        profile={"id": str(user.id), "email": user.email, "display_name": user.display_name,
                 "email_verified_at": user.email_verified_at, "has_password": user.password_hash is not None,
                 "created_at": user.created_at},
        sign_in_methods=[{"provider": i.provider, "email": i.email, "created_at": i.created_at,
                          "last_login_at": i.last_login_at} for i in identities],
        memberships=[{"org_id": str(o.id), "org_name": o.name, "role": m.role, "status": m.status,
                      "weekly_brief": m.weekly_brief, "joined_at": m.created_at} for m, o in memberships],
        invitations=[{"org_name": name, "role": i.role, "status": i.status, "created_at": i.created_at,
                      "expires_at": i.expires_at} for i, name in invitations],
        sessions=[{"method": a.method, "ip": a.ip, "user_agent": a.user_agent, "created_at": a.created_at,
                   "expires_at": a.expires_at, "revoked_at": a.revoked_at} for a in sessions],
        saved_changes=[{"org_id": str(o.id), "org_name": o.name, "competitor": competitor,
                        "title": event_title(e.event_type, e.field_key, e.old_value, e.new_value),
                        "event_type": e.event_type, "confirmed_at": e.confirmed_at, "saved_at": s.created_at}
                       for s, o, competitor, e in saved],
        notifications=[{"org_id": str(n.org_id), "kind": n.kind, "title": n.title, "body": n.body,
                        "created_at": n.created_at, "read_at": n.read_at} for n in notifications],
        support_messages=[{"reference": m.payload["reference"], "name": m.payload["name"],
                           "topic": m.payload["topic"], "message": m.payload["message"], "created_at": m.created_at}
                          for m in messages],
        audit_events=[{"action": e.action, "org_id": str(e.org_id) if e.org_id else None, "target": e.target,
                       "created_at": e.created_at} for e in events],
        audit_events_total=total,
    )
