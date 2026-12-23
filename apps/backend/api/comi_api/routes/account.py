"""Account lifecycle: password reset and change, personal data export,
account and workspace deletion."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from comi_contracts.account import (
    AccountDeleteIn, AccountExport, OwnershipTransferIn, PasswordChangeIn, PasswordForgotIn, PasswordResetIn, WorkspaceDeleteIn,
)
from comi_core.models import AuthSession, Membership, Organization, Outbox, User, utcnow
from comi_core.settings import get_settings
from comi_worker import mail
from comi_api import accounts, export, lifecycle, ratelimit
from comi_api.billing import BillingGateway, get_billing
from comi_api.deps import ADMIN, OWNER, OrgContext, Principal, audit, get_principal, get_session, lock_org, require
from comi_api.errors import ApiError
from comi_api.security import hash_password, normalize_email, same, sign, unsign, verify_password

router = APIRouter(prefix="/v1", tags=["account"])


def _queue_email(db: Session, topic: str, key: str, payload: dict) -> None:
    db.add(Outbox(topic=topic, dedup_key=key, payload=payload))


def _revoke_other_sessions(db: Session, user_id: uuid.UUID, keep: uuid.UUID | None) -> None:
    stmt = update(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    if keep is not None:
        stmt = stmt.where(AuthSession.id != keep)
    db.execute(stmt.values(revoked_at=utcnow()))


# -------------------------------------------------------------- passwords


@router.post("/auth/password/forgot", status_code=202)
def forgot_password(body: PasswordForgotIn, request: Request, db: Session = Depends(get_session)):
    """Email a single-use reset link. Always 202, whether or not the address
    has an account, so the endpoint does not reveal who is signed up."""
    s = get_settings()
    email = normalize_email(str(body.email))
    ratelimit.hit(s.password_reset_rate_per_ip, "reset:ip", ratelimit.client_ip(request))
    ratelimit.hit(s.password_reset_rate_per_email, "reset:email", email)
    user = accounts.find_user_by_email(db, email)
    if user is not None and user.status == "active":
        token = sign(lifecycle.RESET_SALT, {"uid": str(user.id), "fp": lifecycle.password_fingerprint(user)})
        _queue_email(db, "auth.password_reset", f"password-reset:{user.id}:{uuid.uuid4().hex}",
                     {"user_id": str(user.id), "token": token,
                      **mail.password_reset(user.email, token, s.password_reset_ttl_minutes)})
        audit(db, request, "auth.password_reset_requested", actor_user_id=user.id, target=user.id)
        db.commit()
    return Response(status_code=202)


@router.post("/auth/password/reset", status_code=204)
def reset_password(body: PasswordResetIn, request: Request, db: Session = Depends(get_session)):
    """Set a new password from a reset link and end every session. The link
    stops working once the password changes."""
    data = unsign(lifecycle.RESET_SALT, body.token, get_settings().password_reset_ttl_minutes * 60)
    user = db.get(User, uuid.UUID(data["uid"])) if data and "uid" in data else None
    if (user is None or data is None or user.status != "active"
            or not same(str(data.get("fp", "")), lifecycle.password_fingerprint(user))):
        raise ApiError(400, "invalid_token", "this reset link is invalid, expired or already used")
    user.password_hash = hash_password(body.password)
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()  # the link proved control of the address
    _revoke_other_sessions(db, user.id, keep=None)
    _queue_email(db, "auth.password_changed", f"password-changed:{user.id}:{uuid.uuid4().hex}",
                 mail.password_changed(user.email))
    audit(db, request, "auth.password_reset", actor_user_id=user.id, target=user.id)
    db.commit()
    return Response(status_code=204)


@router.post("/auth/password/change", status_code=204)
def change_password(body: PasswordChangeIn, request: Request, principal: Principal = Depends(get_principal),
                    db: Session = Depends(get_session)):
    """Change (or, for SSO-only accounts, set) the password. Other sessions end."""
    s = get_settings()
    ratelimit.hit(s.login_rate_per_email, "login:email", principal.user.email)
    user = db.get(User, principal.user.id)
    assert user is not None
    if user.password_hash is not None:
        ok, _ = verify_password(user.password_hash, body.current_password or "")
        if not ok:
            raise ApiError(403, "invalid_credentials", "the current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    _revoke_other_sessions(db, user.id, keep=principal.auth.id)
    _queue_email(db, "auth.password_changed", f"password-changed:{user.id}:{uuid.uuid4().hex}",
                 mail.password_changed(user.email))
    audit(db, request, "auth.password_changed", actor_user_id=user.id, target=user.id)
    db.commit()
    return Response(status_code=204)


# ------------------------------------------------------ export and delete


@router.get("/auth/me/export", response_model=AccountExport)
def export_account(request: Request, principal: Principal = Depends(get_principal), db: Session = Depends(get_session)):
    """Everything stored about the caller as a person, as JSON."""
    ratelimit.hit(get_settings().account_export_rate_per_user, "account-export", str(principal.user.id))
    result = export.build(db, principal.user)
    audit(db, request, "auth.data_exported", actor_user_id=principal.user.id, target=principal.user.id)
    db.commit()
    return result


@router.delete("/auth/me", status_code=204)
def delete_account(body: AccountDeleteIn, request: Request, principal: Principal = Depends(get_principal),
                   db: Session = Depends(get_session), gateway: BillingGateway = Depends(get_billing)):
    """Delete the caller's account and personal data. 409 ``sole_owner`` when
    a shared workspace would be left without an owner; 409
    ``subscription_active`` when a workspace that would be deleted is paid."""
    user = db.get(User, principal.user.id)
    assert user is not None
    if normalize_email(str(body.confirm_email)) != user.email:
        raise ApiError(422, "confirmation_mismatch", "type your account's email address to confirm")
    if user.password_hash is not None:
        ratelimit.hit(get_settings().login_rate_per_email, "login:email", user.email)
        ok, _ = verify_password(user.password_hash, body.password or "")
        if not ok:
            raise ApiError(403, "invalid_credentials", "the password is incorrect")
    plan = lifecycle.plan_account_deletion(db, user, gateway)
    if user.email_verified_at is not None:
        _queue_email(db, "auth.account_deleted", f"account-deleted:{user.id}", mail.account_deleted(user.email))
    for org in plan.delete_orgs:
        audit(db, request, "org.deleted", actor_user_id=user.id, org_id=org.id, target=org.id,
              details={"reason": "owner deleted their account"})
    for m in plan.leave:
        audit(db, request, "member.removed", actor_user_id=user.id, org_id=m.org_id, target=user.id,
              details={"role": m.role, "reason": "account deleted"})
    lifecycle.delete_account(db, user, plan)
    audit(db, request, "auth.account_deleted", actor_user_id=user.id, target=user.id)
    db.commit()
    response = Response(status_code=204)
    accounts.clear_session_cookie(response)
    return response


@router.delete("/orgs/{org_id}", status_code=204)
def delete_workspace(org_id: uuid.UUID, body: WorkspaceDeleteIn, request: Request,
                     ctx: OrgContext = Depends(require(OWNER)), db: Session = Depends(get_session),
                     gateway: BillingGateway = Depends(get_billing)):
    """Owner only: delete the workspace. Checks stop, members lose access and
    pending invitations are revoked. 409 ``subscription_active`` while a paid
    subscription is live."""
    if body.confirm_name.strip() != ctx.org.name:
        raise ApiError(422, "confirmation_mismatch", "type the workspace name to confirm")
    org = db.get(Organization, ctx.org_id)
    assert org is not None
    lifecycle.end_billing(db, org, gateway, "deleting the workspace")
    lifecycle.delete_workspace(db, org)
    audit(db, request, "org.deleted", actor_user_id=ctx.user_id, org_id=org.id, target=org.id)
    db.commit()
    return Response(status_code=204)


@router.post("/orgs/{org_id}/transfer-ownership", status_code=204)
def transfer_ownership(org_id: uuid.UUID, body: OwnershipTransferIn, request: Request,
                       ctx: OrgContext = Depends(require(OWNER)), db: Session = Depends(get_session)):
    """Owner only: make an active member the owner; the caller becomes an admin."""
    lock_org(db, ctx.org_id)
    target = db.execute(select(Membership).where(
        Membership.org_id == ctx.org_id, Membership.user_id == body.user_id, Membership.status == "active",
    )).scalar_one_or_none()
    if target is None or target.user_id == ctx.user_id:
        raise ApiError(422, "invalid_member", "choose another active member of this workspace")
    previous = target.role
    target.role = OWNER
    me = db.get(Membership, ctx.membership.id)
    assert me is not None
    me.role = ADMIN
    audit(db, request, "org.ownership_transferred", actor_user_id=ctx.user_id, org_id=ctx.org_id,
          target=body.user_id, details={"previous_role": previous})
    db.commit()
    return Response(status_code=204)
