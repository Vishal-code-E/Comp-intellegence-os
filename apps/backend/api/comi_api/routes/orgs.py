"""Organizations, members and invitations."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_contracts.plans import MemberUpdate
from comi_contracts.workspace import NotificationPrefs, NotificationPrefsUpdate, OrgUpdate
from comi_contracts.tenant import (
    InviteAccept, InviteAccepted, InviteCreate, InviteOut, MemberOut, OrgCreate, OrgLimits, OrgOut,
    OrgUsage, PlanOut,
)
from comi_core.models import Invitation, Membership, User, utcnow
from comi_core.settings import get_settings
from comi_worker import briefs, quota
from comi_worker.outbox import get_sender
from comi_api import entitlements as ent
from comi_api import tenancy
from comi_api.errors import ApiError
from comi_api.deps import (
    ALL_ROLES, MANAGE_TEAM, OrgContext, Principal, audit, get_principal, get_session, org_context, require,
)

router = APIRouter(prefix="/v1", tags=["organizations"])


def org_out(db: Session, ctx: OrgContext) -> OrgOut:
    now = utcnow()
    limits = ent.all_limits(db, ctx.org_id, now)
    seats = ent.seat_usage(db, ctx.org_id, now)
    period = quota.current_period(db, ctx.org_id, now)
    current = ent.current_subscription(db, ctx.org_id, now)  # (subscription, plan)
    sub, plan = current if current else (None, None)
    return OrgOut(
        id=ctx.org.id, name=ctx.org.name, status=ctx.org.status, role=ctx.role, created_at=ctx.org.created_at,
        plan=PlanOut(code=plan.code, version=plan.version, name=plan.name) if plan else None,
        subscription_status=sub.status if sub else None,
        current_period_end=sub.current_period_end if sub else None,
        limits=OrgLimits(**limits),
        usage=OrgUsage(
            seats_used=seats.used, members=seats.members, pending_invites=seats.pending_invites,
            competitors=ent.active_competitors(db, ctx.org_id), active_pages=ent.active_pages(db, ctx.org_id),
            checks_used=quota.used(db, ctx.org_id, period), period=period,
        ),
    )


@router.post("/orgs", response_model=OrgOut, status_code=201)
def create_org(body: OrgCreate, request: Request, principal: Principal = Depends(get_principal),
               db: Session = Depends(get_session)):
    user = db.get(User, principal.user.id)
    assert user is not None
    org = tenancy.create_org(db, user, body.name)
    audit(db, request, "org.created", actor_user_id=user.id, org_id=org.id, target=org.id,
          details={"name": org.name})
    db.commit()
    membership = db.execute(select(Membership).where(Membership.org_id == org.id,
                                                     Membership.user_id == user.id)).scalar_one()
    return org_out(db, OrgContext(principal=principal, org=org, membership=membership))


@router.get("/orgs/{org_id}", response_model=OrgOut)
def get_org(ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session)):
    return org_out(db, ctx)


@router.patch("/orgs/{org_id}", response_model=OrgOut)
def update_org(body: OrgUpdate, request: Request, ctx: OrgContext = Depends(require(*MANAGE_TEAM)),
               db: Session = Depends(get_session)):
    """Rename the workspace (Owner and Admin)."""
    name = body.name.strip()
    if not name:
        raise ApiError(422, "validation_error", "name must not be blank", [{"loc": ["body", "name"]}])
    old = ctx.org.name
    ctx.org.name = name
    audit(db, request, "org.renamed", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=ctx.org_id,
          details={"name": name, "previous": old})
    db.commit()
    return org_out(db, ctx)


@router.get("/orgs/{org_id}/members", response_model=list[MemberOut])
def list_members(ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session)):
    rows = db.execute(
        select(Membership, User).join(User, User.id == Membership.user_id)
        .where(Membership.org_id == ctx.org_id, Membership.status.in_(("active", "suspended")))
        .order_by(Membership.created_at, User.email)
    ).all()
    return [MemberOut(user_id=u.id, email=u.email, display_name=u.display_name, role=m.role, status=m.status,
                      status_reason=m.status_reason, joined_at=m.created_at) for m, u in rows]


@router.patch("/orgs/{org_id}/members/{user_id}", response_model=MemberOut)
def update_member(user_id: uuid.UUID, body: MemberUpdate, request: Request,
                  ctx: OrgContext = Depends(require(*MANAGE_TEAM)), db: Session = Depends(get_session)):
    """Reactivate (seat limit re-checked, 409) or suspend a member, or change
    a non-owner's role. Suspension frees the seat; nobody is deleted."""
    m = tenancy.update_member(db, ctx.org_id, ctx.membership, user_id, body.status, body.role)
    user = db.get(User, m.user_id)
    assert user is not None
    audit(db, request, "member.updated", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=user_id,
          details=body.model_dump(exclude_none=True))
    db.commit()
    return MemberOut(user_id=user.id, email=user.email, display_name=user.display_name, role=m.role,
                     status=m.status, status_reason=m.status_reason, joined_at=m.created_at)


@router.delete("/orgs/{org_id}/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(org_context),
                  db: Session = Depends(get_session)):
    """Owner: anyone but the last owner. Admin: analysts and viewers. Any
    member may remove themselves."""
    removed = tenancy.remove_member(db, ctx.org_id, ctx.membership, user_id)
    audit(db, request, "member.removed", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=user_id,
          details={"role": removed.role})
    db.commit()
    return Response(status_code=204)


def _prefs(ctx: OrgContext) -> NotificationPrefs:
    settings = get_settings()
    return NotificationPrefs(weekly_brief=ctx.membership.weekly_brief,
                             delivery_available=get_sender(settings) is not None,
                             next_brief_at=briefs.next_send(utcnow(), settings.weekly_brief_hour_utc))


@router.get("/orgs/{org_id}/notifications", response_model=NotificationPrefs)
def read_notifications(ctx: OrgContext = Depends(require(*ALL_ROLES))):
    return _prefs(ctx)


@router.patch("/orgs/{org_id}/notifications", response_model=NotificationPrefs)
def update_notifications(body: NotificationPrefsUpdate, ctx: OrgContext = Depends(require(*ALL_ROLES)),
                         db: Session = Depends(get_session)):
    """The caller's own weekly brief email, on or off."""
    ctx.membership.weekly_brief = body.weekly_brief
    db.commit()
    return _prefs(ctx)


@router.get("/orgs/{org_id}/invites", response_model=list[InviteOut])
def list_invites(ctx: OrgContext = Depends(require(*MANAGE_TEAM)), db: Session = Depends(get_session)):
    return db.execute(
        select(Invitation).where(Invitation.org_id == ctx.org_id).order_by(Invitation.created_at.desc())
    ).scalars().all()


@router.post("/orgs/{org_id}/invites", response_model=InviteOut, status_code=201)
def create_invite(body: InviteCreate, request: Request, ctx: OrgContext = Depends(require(*MANAGE_TEAM)),
                  db: Session = Depends(get_session)):
    """Reserve a seat and email an invitation (via the outbox). 409
    ``seats_limit_reached`` when active members + pending invites are at the cap."""
    invite, _token = tenancy.create_invite(db, ctx.org_id, ctx.user_id, str(body.email), body.role)
    audit(db, request, "invite.created", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=invite.id,
          details={"email": invite.email, "role": invite.role})
    db.commit()
    return invite


@router.delete("/orgs/{org_id}/invites/{invite_id}", response_model=InviteOut)
def revoke_invite(invite_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(require(*MANAGE_TEAM)),
                  db: Session = Depends(get_session)):
    """Revoke a pending invitation and release its seat."""
    invite = tenancy.revoke_invite(db, ctx.org_id, invite_id)
    audit(db, request, "invite.revoked", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=invite.id)
    db.commit()
    return invite


@router.post("/invites/accept", response_model=InviteAccepted)
def accept_invite(body: InviteAccept, request: Request, principal: Principal = Depends(get_principal),
                  db: Session = Depends(get_session)):
    """Accept with the emailed token. The signed-in account's verified email
    must match the invitation."""
    user = db.get(User, principal.user.id)
    assert user is not None
    membership = tenancy.accept_invite(db, user, body.token)
    audit(db, request, "invite.accepted", actor_user_id=user.id, org_id=membership.org_id, target=user.id,
          details={"role": membership.role})
    db.commit()
    return InviteAccepted(org_id=membership.org_id, role=membership.role)
