"""Account and workspace deletion (GDPR erasure) and password reset tokens.

Deleting an account anonymizes the user row (its id stays, so audit logs and
other members' history keep their references) and removes everything that
identifies the person: email, name, password, sign-in identities, sessions,
saved changes, notifications, queued and sent emails, and their address on
old invitations. Workspaces the person shares stay with
their other owners; a workspace where they are the only member is deleted
with them. Deleting a workspace marks it deleted, archives its watches (no
more checks) and revokes pending invitations; a paid subscription must be
canceled first, and an open Checkout page is closed, so nobody is billed for a
deleted workspace."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from comi_core.models import (
    AuthSession, Invitation, Membership, Notification, Organization, Outbox, SavedEvent, User, UserIdentity, Watch,
    utcnow,
)
from comi_worker import billing
from comi_api.billing import BillingGateway
from comi_api.deps import OWNER, lock_org
from comi_api.errors import ApiError

RESET_SALT = "comi.password-reset"


def password_fingerprint(user: User) -> str:
    """Changes whenever the password does, so a reset link works only once."""
    return hashlib.sha256((user.password_hash or f"none:{user.id}").encode()).hexdigest()[:20]


def end_billing(db: Session, org: Organization, gateway: BillingGateway, before: str) -> None:
    """Lock the workspace and make sure nothing can be charged to it any more.
    Call before changing anything: a checkout that turns out to be paid is
    committed, and the deletion refused."""
    lock_org(db, org.id)
    try:
        if not billing.has_provider_subscription(billing.org_subscription(db, org.id)):
            gateway.close_checkouts(db, org.id)
    except billing.BillingError as exc:
        raise ApiError(exc.status, exc.code, exc.message, exc.details)
    if billing.has_provider_subscription(billing.org_subscription(db, org.id)):
        raise ApiError(409, "subscription_active", f"cancel the {org.name} subscription in Billing before {before}",
                       {"org_id": str(org.id)})


def delete_workspace(db: Session, org: Organization) -> None:
    """The caller has called ``end_billing``."""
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


def plan_account_deletion(db: Session, user: User, gateway: BillingGateway) -> DeletionPlan:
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
        end_billing(db, org, gateway, "deleting your account")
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
    erased = f"deleted-{user.id}@deleted.invalid"
    # Their emails, except the one that confirms the deletion. A message to
    # support is not one of them: it still has to reach the team.
    theirs = [Outbox.payload["user_id"].astext == str(user.id)]
    if user.email_verified_at is not None:
        # Only for an address they proved is theirs: signing up with somebody
        # else's must not give power over that person's invitations.
        theirs.append(Outbox.payload["to"].astext == user.email)
        mine = Invitation.email == user.email
        db.execute(update(Invitation).where(mine, Invitation.status == "pending")
                   .values(status="revoked", updated_at=now))
        db.execute(update(Invitation).where(mine).values(email=erased))
    db.execute(delete(Outbox).where(Outbox.topic.not_in(("auth.account_deleted", "support.contact")), or_(*theirs)))
    user.email = erased
    user.display_name = None
    user.password_hash = None
    user.email_verified_at = None
    user.is_staff = False
    user.status = "deleted"
