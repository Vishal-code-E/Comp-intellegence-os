"""Organizations, invitations and memberships (Sections 05 and 06).

Seat accounting: seats used = active memberships (Owner included) + pending
unexpired invitations. Creating an invitation reserves a seat under the org
row lock, so concurrent invites at the cap cannot both succeed. Acceptance
turns the reservation into a membership in one transaction (the count does
not change). Revocation and expiry release it. A downgrade never removes
members: it only blocks new invitations until usage fits.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from comi_core.models import (
    Invitation, Membership, Organization, Outbox, Subscription, User, utcnow,
)
from comi_core.settings import get_settings
from comi_worker import mail
from comi_api import entitlements as ent
from comi_api.deps import ADMIN, OWNER, lock_org
from comi_api.errors import ApiError, conflict, forbidden, not_found
from comi_api.security import new_token, normalize_email, token_digest


def ensure_trial_available(db: Session, user: User) -> None:
    """One person cannot keep starting free trials in new workspaces: while
    they own COMI_TRIAL_ORGS_PER_USER workspaces that never subscribed
    (trial running or over), they subscribe one before creating another."""
    settings = get_settings()
    if settings.trial_orgs_per_user <= 0 or not settings.trial_expiry_enabled:
        return
    db.execute(select(User.id).where(User.id == user.id).with_for_update())  # two requests at once
    trials = db.execute(
        select(func.count(func.distinct(Subscription.org_id)))
        .join(Membership, Membership.org_id == Subscription.org_id)
        .join(Organization, Organization.id == Subscription.org_id)
        .where(Membership.user_id == user.id, Membership.role == OWNER, Organization.status == "active",
               Subscription.status == "trialing", Subscription.provider_subscription_id.is_(None))
    ).scalar_one()
    if trials >= settings.trial_orgs_per_user:
        raise ApiError(409, "trial_limit_reached",
                       "you already have a workspace on a free trial; subscribe it before creating another",
                       {"limit": settings.trial_orgs_per_user})


def create_org(db: Session, user: User, name: str) -> Organization:
    ensure_trial_available(db, user)
    now = utcnow()
    org = Organization(name=name.strip())
    db.add(org)
    db.flush()
    db.add(Membership(org_id=org.id, user_id=user.id, role=OWNER, status="active"))
    ent.provision_default_plan(db, org.id, now)
    db.flush()
    return org


def expire_stale_invites(db: Session, org_id: uuid.UUID | None = None, now: datetime | None = None) -> int:
    now = now or utcnow()
    stmt = update(Invitation).where(Invitation.status == "pending", Invitation.expires_at <= now)
    if org_id is not None:
        stmt = stmt.where(Invitation.org_id == org_id)
    return db.execute(stmt.values(status="expired", updated_at=now)).rowcount or 0


def create_invite(db: Session, org_id: uuid.UUID, actor_id: uuid.UUID, email: str, role: str
                  ) -> tuple[Invitation, str]:
    """Reserve a seat and create a pending invitation. Returns (invite, token);
    the token only leaves through the outbox email."""
    now = utcnow()
    email = normalize_email(email)
    lock_org(db, org_id)
    expire_stale_invites(db, org_id, now)
    member = db.execute(
        select(Membership.id).join(User, User.id == Membership.user_id)
        .where(Membership.org_id == org_id, Membership.status == "active", User.email == email)
    ).first()
    if member is not None:
        raise conflict("already_member", "this person is already a member")
    pending = db.execute(
        select(Invitation.id).where(Invitation.org_id == org_id, Invitation.email == email,
                                    Invitation.status == "pending")
    ).first()
    if pending is not None:
        raise conflict("invite_exists", "a pending invitation for this email already exists",
                       {"invite_id": str(pending[0])})
    ent.ensure(db, org_id, ent.SEATS, ent.seat_usage(db, org_id, now).used, now)
    token = new_token()
    invite = Invitation(org_id=org_id, email=email, role=role, status="pending", invited_by=actor_id,
                        token_hash=token_digest(token),
                        expires_at=now + timedelta(hours=get_settings().invite_ttl_hours))
    db.add(invite)
    db.flush()
    org_name = db.get(Organization, org_id).name
    db.add(Outbox(topic="invite.created", dedup_key=f"invite:{invite.id}", payload={
        "invite_id": str(invite.id), "org_id": str(org_id), "email": email, "role": role,
        "token": token, "expires_at": invite.expires_at.isoformat(),
        **mail.invite(email, org_name, role, token),
    }))
    return invite, token


def revoke_invite(db: Session, org_id: uuid.UUID, invite_id: uuid.UUID) -> Invitation:
    lock_org(db, org_id)
    invite = db.get(Invitation, invite_id)
    if invite is None or invite.org_id != org_id:
        raise not_found("invitation")
    if invite.status != "pending":
        raise conflict("invite_not_pending", f"invitation is {invite.status}")
    invite.status, invite.updated_at = "revoked", utcnow()
    return invite


def accept_invite(db: Session, user: User, token: str) -> Membership:
    now = utcnow()
    found = db.execute(select(Invitation).where(Invitation.token_hash == token_digest(token))).scalar_one_or_none()
    if found is None:
        raise not_found("invitation")
    lock_org(db, found.org_id)
    invite = db.execute(select(Invitation).where(Invitation.id == found.id).with_for_update()).scalar_one()
    db.refresh(invite)
    if invite.status == "pending" and invite.expires_at <= now:
        invite.status, invite.updated_at = "expired", now
        db.commit()  # persist the expiry (releases the seat) before answering
        raise ApiError(410, "invite_expired", "this invitation has expired")
    if invite.status != "pending":
        raise ApiError(410 if invite.status in ("expired", "revoked") else 409,
                       f"invite_{invite.status}", f"this invitation is {invite.status}")
    if user.email_verified_at is None:
        raise ApiError(403, "email_not_verified", "verify your email address before accepting invitations")
    if user.email != invite.email:
        raise ApiError(403, "invite_email_mismatch", "this invitation was sent to a different email address")
    org = db.get(Organization, invite.org_id)
    if org is None or org.status != "active":
        raise not_found("invitation")
    membership = db.execute(
        select(Membership).where(Membership.org_id == invite.org_id, Membership.user_id == user.id)
        .with_for_update()
    ).scalar_one_or_none()
    if membership is not None and membership.status == "active":
        raise conflict("already_member", "you are already a member of this organization")
    if membership is None:
        membership = Membership(org_id=invite.org_id, user_id=user.id, role=invite.role, status="active")
        db.add(membership)
    else:  # previously removed: reactivate with the invited role
        membership.role, membership.status = invite.role, "active"
    # Consume the seat reservation: same transaction, count unchanged.
    invite.status, invite.accepted_by, invite.updated_at = "accepted", user.id, now
    db.flush()
    return membership


def remove_member(db: Session, org_id: uuid.UUID, actor: Membership, target_user_id: uuid.UUID) -> Membership:
    """Owner removes anyone; Admin removes Analysts and Viewers; any member may
    leave. The last active Owner cannot be removed."""
    lock_org(db, org_id)
    target = db.execute(
        select(Membership).where(Membership.org_id == org_id, Membership.user_id == target_user_id,
                                 Membership.status == "active").with_for_update()
    ).scalar_one_or_none()
    if target is None:
        raise not_found("member")
    leaving = target.user_id == actor.user_id
    if not leaving:
        if actor.role not in (OWNER, ADMIN):
            raise forbidden()
        if actor.role == ADMIN and target.role in (OWNER, ADMIN):
            raise forbidden("admins can only remove analysts and viewers")
    if target.role == OWNER:
        owners = db.execute(
            select(Membership.id).where(Membership.org_id == org_id, Membership.role == OWNER,
                                        Membership.status == "active")
        ).all()
        if len(owners) <= 1:
            raise conflict("last_owner", "an organization must keep at least one owner")
    target.status = "removed"
    return target


def update_member(db: Session, org_id: uuid.UUID, actor: Membership, target_user_id: uuid.UUID,
                  status: str | None, role: str | None) -> Membership:
    """Reactivate or suspend a member, or change a non-owner's role.
    Activation re-checks the seat limit (409). Owners are not changed here
    (ownership moves with POST /transfer-ownership). Admins manage analysts and viewers."""
    now = utcnow()
    lock_org(db, org_id)
    target = db.execute(
        select(Membership).where(Membership.org_id == org_id, Membership.user_id == target_user_id,
                                 Membership.status.in_(("active", "suspended"))).with_for_update()
    ).scalar_one_or_none()
    if target is None:
        raise not_found("member")
    if actor.role not in (OWNER, ADMIN):
        raise forbidden()
    if target.role == OWNER:
        raise conflict("owner_unchangeable", "owners cannot be suspended or re-roled")
    if actor.role == ADMIN and (target.role == ADMIN or role == ADMIN):
        raise forbidden("admins can only manage analysts and viewers")
    if target.user_id == actor.user_id:
        raise conflict("cannot_change_self", "use DELETE to leave the organization")
    if status == "active" and target.status == "suspended":
        expire_stale_invites(db, org_id, now)
        ent.ensure(db, org_id, ent.SEATS, ent.seat_usage(db, org_id, now).used, now)
        target.status, target.status_reason = "active", None
    elif status == "suspended" and target.status == "active":
        target.status, target.status_reason = "suspended", "suspended by an administrator"
    if role is not None:
        target.role = role
    db.flush()
    return target
