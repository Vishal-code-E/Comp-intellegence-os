"""Account and workspace deletion (GDPR erasure) and password reset tokens.

Deleting an account anonymizes the user row (its id stays, so audit logs and
other members' history keep their references) and removes everything that
identifies the person: email, name, password, sign-in identities, sessions,
saved changes and notifications. Workspaces the person shares stay with
their other owners; a workspace where they are the only member is deleted
with them. Deleting a workspace marks it deleted, archives its watches (no
more checks) and revokes pending invitations; a paid subscription must be
canceled first so nobody is billed for a deleted workspace."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from comi_core.models import (
    AuthSession, Invitation, Membership, Notification, Organization, SavedEvent, User, UserIdentity, Watch, utcnow,
)
from comi_worker import billing
from comi_api.deps import OWNER
from comi_api.errors import ApiError

RESET_SALT = "comi.password-reset"


def password_fingerprint(user: User) -> str:
    """Changes whenever the password does, so a reset link works only once."""
    return hashlib.sha256((user.password_hash or f"none:{user.id}").encode()).hexdigest()[:20]


def delete_workspace(db: Session, org: Organization) -> None:
    sub = billing._org_subscription(db, org.id)
    if billing.has_provider_subscription(sub):
        raise ApiError(409, "subscription_active",
                       f"cancel the {org.name} subscription in Billing before deleting the workspace",
                       {"org_id": str(org.id)})
    now = utcnow()
    org.status = "deleted"
    db.execute(update(Watch).where(Watch.org_id == org.id, Watch.status != "archived")
               .values(status="archived", status_reason="workspace deleted"))
    db.execute(update(Invitation).where(Invitation.org_id == org.id, Invitation.status == "pending")
               .values(status="revoked", updated_at=now))
    db.execute(update(Membership).where(Membership.org_id == org.id, Membership.status != "removed")
               .values(status="removed", status_reason="workspace deleted"))


@dataclass
class DeletionPlan:
    leave: list[Membership] = field(default_factory=list)
    delete_orgs: list[Organization] = field(default_factory=list)


def plan_account_deletion(db: Session, user: User) -> DeletionPlan:
    """What deleting ``user`` does to each workspace, or 409 if a workspace
    would be left without an owner."""
    plan = DeletionPlan()
    blocked: list[dict] = []
    rows = db.execute(
        select(Membership, Organization).join(Organization, Organization.id == Membership.org_id)
        .where(Membership.user_id == user.id, Membership.status.in_(("active", "suspended")),
               Organization.status == "active")
    ).all()
    for m, org in rows:
        others = db.execute(select(Membership.role).where(
            Membership.org_id == org.id, Membership.user_id != user.id, Membership.status == "active")).scalars().all()
        if m.role == OWNER and OWNER not in others:
            if others:
                blocked.append({"org_id": str(org.id), "org_name": org.name})
                continue
            plan.delete_orgs.append(org)
        else:
            plan.leave.append(m)
    if blocked:
        raise ApiError(409, "sole_owner",
                       "make someone else an owner of these workspaces first, or delete them",
                       {"workspaces": blocked})
    for org in plan.delete_orgs:
        sub = billing._org_subscription(db, org.id)
        if billing.has_provider_subscription(sub):
            raise ApiError(409, "subscription_active",
                           f"cancel the {org.name} subscription in Billing before deleting your account",
                           {"org_id": str(org.id)})
    return plan


def delete_account(db: Session, user: User, plan: DeletionPlan) -> None:
    now = utcnow()
    for org in plan.delete_orgs:
        delete_workspace(db, org)
    for m in plan.leave:
        m.status, m.status_reason = "removed", "account deleted"
    db.execute(update(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
               .values(revoked_at=now))
    db.execute(delete(UserIdentity).where(UserIdentity.user_id == user.id))
    db.execute(delete(SavedEvent).where(SavedEvent.user_id == user.id))
    db.execute(delete(Notification).where(Notification.user_id == user.id))
    db.execute(update(Invitation).where(Invitation.email == user.email, Invitation.status == "pending")
               .values(status="revoked", updated_at=now))
    user.email = f"deleted-{user.id}@deleted.invalid"
    user.display_name = None
    user.password_hash = None
    user.email_verified_at = None
    user.is_staff = False
    user.status = "deleted"
