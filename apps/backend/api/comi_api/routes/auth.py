"""Authentication routes: email/password, OIDC (Google, Microsoft), sessions."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from comi_contracts.tenant import (
    IdentityOut, LoginIn, MeOut, MembershipSummary, Provider, RegisterIn, VerifyEmailIn,
)
from comi_contracts.workspace import ProfileUpdate
from comi_core.models import AuthSession, Membership, Organization, User, UserIdentity, utcnow
from comi_core.settings import get_settings
from comi_api import accounts, ratelimit
from comi_api.deps import Principal, audit, get_principal, get_session, optional_principal
from comi_api.errors import ApiError, error_body
from comi_api.oidc import OIDCError, OIDCRegistry, get_oidc
from comi_api.security import (
    OIDC_COOKIE, hash_password, normalize_email, same, sign, token_digest, unsign, verify_password,
)

router = APIRouter(prefix="/v1/auth", tags=["auth"])

FLOW_SALT = "comi.oidc-flow"
FLOW_MAX_AGE_S = 600


def me_out(db: Session, user: User, csrf_token: str) -> MeOut:
    identities = db.execute(
        select(UserIdentity).where(UserIdentity.user_id == user.id).order_by(UserIdentity.provider)
    ).scalars().all()
    memberships = db.execute(
        select(Membership, Organization).join(Organization, Organization.id == Membership.org_id)
        .where(Membership.user_id == user.id, Membership.status.in_(("active", "suspended")),
               Organization.status == "active")
        .order_by(Organization.created_at)
    ).all()
    return MeOut(
        id=user.id, email=user.email, display_name=user.display_name,
        email_verified=user.email_verified_at is not None, has_password=user.password_hash is not None,
        is_staff=user.is_staff,
        identities=[IdentityOut.model_validate(i) for i in identities],
        memberships=[MembershipSummary(org_id=o.id, org_name=o.name, role=m.role, status=m.status)
                     for m, o in memberships],
        csrf_token=csrf_token,
    )


def _signed_in(db: Session, request: Request, response: Response, user: User, method: str) -> MeOut:
    token, auth = accounts.create_session(db, user, method, request)
    accounts.set_session_cookie(response, token)
    return me_out(db, user, auth.csrf_token)


# ------------------------------------------------------- email/password


@router.post("/register", response_model=MeOut, status_code=201)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_session)):
    s = get_settings()
    ratelimit.hit(s.login_rate_per_ip, "register:ip", ratelimit.client_ip(request))
    email = normalize_email(str(body.email))
    if accounts.find_user_by_email(db, email) is not None:
        raise ApiError(409, "email_taken", "an account with this email already exists")
    user = User(email=email, display_name=body.display_name, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "email_taken", "an account with this email already exists")
    accounts.queue_verification_email(db, user)
    out = _signed_in(db, request, response, user, "password")
    audit(db, request, "auth.registered", actor_user_id=user.id, target=user.id)
    db.commit()
    return out


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_session)):
    s = get_settings()
    email = normalize_email(str(body.email))
    ratelimit.hit(s.login_rate_per_ip, "login:ip", ratelimit.client_ip(request))
    ratelimit.hit(s.login_rate_per_email, "login:email", email)
    user = accounts.find_user_by_email(db, email)
    ok, rehash = verify_password(user.password_hash if user else None, body.password)
    if user is None or not ok or user.status != "active":
        audit(db, request, "auth.login_failed", actor_user_id=user.id if user else None,
              details={"email_hash": token_digest(email)[:16]})
        db.commit()
        raise ApiError(401, "invalid_credentials", "email or password is incorrect")
    if rehash:
        user.password_hash = rehash
    out = _signed_in(db, request, response, user, "password")
    audit(db, request, "auth.login", actor_user_id=user.id, details={"method": "password"})
    db.commit()
    return out


@router.post("/logout", status_code=204)
def logout(request: Request, principal: Principal = Depends(get_principal), db: Session = Depends(get_session)):
    auth = db.get(AuthSession, principal.auth.id)
    if auth is not None and auth.revoked_at is None:
        auth.revoked_at = utcnow()
    audit(db, request, "auth.logout", actor_user_id=principal.user.id)
    db.commit()
    response = Response(status_code=204)
    accounts.clear_session_cookie(response)
    return response


@router.get("/me", response_model=MeOut)
def me(principal: Principal = Depends(get_principal), db: Session = Depends(get_session)):
    return me_out(db, principal.user, principal.auth.csrf_token)


@router.patch("/me", response_model=MeOut)
def update_me(body: ProfileUpdate, request: Request, principal: Principal = Depends(get_principal),
              db: Session = Depends(get_session)):
    """Change the caller's display name (blank clears it)."""
    user = db.get(User, principal.user.id)
    assert user is not None
    if "display_name" in body.model_fields_set:
        user.display_name = (body.display_name or "").strip() or None
    audit(db, request, "auth.profile_updated", actor_user_id=user.id, target=user.id)
    db.commit()
    return me_out(db, user, principal.auth.csrf_token)


@router.post("/verify-email", status_code=204)
def verify_email(body: VerifyEmailIn, request: Request, db: Session = Depends(get_session)):
    user = accounts.verify_email_token(db, body.token)
    audit(db, request, "auth.email_verified", actor_user_id=user.id, target=user.id)
    db.commit()
    return Response(status_code=204)


@router.post("/verify-email/resend", status_code=202)
def resend_verification(request: Request, principal: Principal = Depends(get_principal),
                        db: Session = Depends(get_session)):
    ratelimit.hit("3/hour", "verify-resend", str(principal.user.id))
    user = db.get(User, principal.user.id)
    assert user is not None
    if user.email_verified_at is None:
        accounts.queue_verification_email(db, user)
        audit(db, request, "auth.verification_resent", actor_user_id=user.id)
        db.commit()
    return Response(status_code=202)


# ------------------------------------------------------------------ OIDC


def _redirect_uri(provider: str) -> str:
    return f"{get_settings().public_api_url.rstrip('/')}/v1/auth/{provider}/callback"


def _provider(oidc: OIDCRegistry, name: str):
    provider = oidc.get(name)
    if provider is None:
        raise ApiError(404, "unknown_provider", f"sign-in provider {name!r} is not enabled")
    return provider


@router.get("/providers", response_model=list[Provider])
def providers(oidc: OIDCRegistry = Depends(get_oidc)):
    """Sign-in providers configured on this deployment (for the sign-in page)."""
    return oidc.names


@router.get("/{provider}/login", status_code=302,
            responses={302: {"description": "Redirect to the provider's authorization endpoint"}})
def oidc_login(provider: str, request: Request, link: bool = False,
               principal: Principal | None = Depends(optional_principal),
               oidc: OIDCRegistry = Depends(get_oidc)):
    """Start the authorization code flow with PKCE. With ``link=true`` the
    signed-in user links this provider to their account instead."""
    s = get_settings()
    ratelimit.hit(s.sso_rate_per_ip, "sso:ip", ratelimit.client_ip(request))
    p = _provider(oidc, provider)
    if link and principal is None:
        raise ApiError(401, "unauthenticated", "sign in before linking a provider")
    try:
        url, flow = p.begin(_redirect_uri(provider))
    except OIDCError as exc:
        raise ApiError(exc.status, exc.code, exc.message)
    cookie = sign(FLOW_SALT, {
        "p": provider, "s": flow["state"], "n": flow["nonce"], "v": flow["verifier"],
        "u": str(principal.user.id) if link and principal else None,
    })
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(OIDC_COOKIE, cookie, max_age=FLOW_MAX_AGE_S, path="/v1/auth", httponly=True,
                        secure=s.cookie_secure, samesite="lax")
    return response


@router.get("/{provider}/callback", status_code=303,
            responses={303: {"description": "Signed in; redirect to the web app"}})
def oidc_callback(provider: str, request: Request, code: str | None = None, state: str | None = None,
                  error: str | None = None, db: Session = Depends(get_session),
                  principal: Principal | None = Depends(optional_principal),
                  oidc: OIDCRegistry = Depends(get_oidc)):
    s = get_settings()
    try:
        ratelimit.hit(s.sso_rate_per_ip, "sso:ip", ratelimit.client_ip(request))
        user, outcome = _complete(provider, request, code, state, error, db, principal, oidc)
        response = RedirectResponse(s.post_login_redirect, status_code=303)
        token, _auth = accounts.create_session(db, user, provider, request)
        accounts.set_session_cookie(response, token)
        audit(db, request, f"auth.sso_{outcome}", actor_user_id=user.id, details={"provider": provider})
        db.commit()
    except ApiError as exc:
        db.rollback()
        response = JSONResponse(status_code=exc.status, headers=exc.headers,
                                content=error_body(request, exc.code, exc.message, exc.details))
    # The flow cookie is single use, success or not.
    response.delete_cookie(OIDC_COOKIE, path="/v1/auth", httponly=True, secure=s.cookie_secure, samesite="lax")
    return response


def _complete(provider: str, request: Request, code: str | None, state: str | None, error: str | None,
              db: Session, principal: Principal | None, oidc: OIDCRegistry):
    p = _provider(oidc, provider)
    flow = unsign(FLOW_SALT, request.cookies.get(OIDC_COOKIE, ""), FLOW_MAX_AGE_S)
    if flow is None or flow.get("p") != provider or not state or not same(state, str(flow.get("s", ""))):
        raise ApiError(400, "invalid_state", "sign-in session is missing, expired or does not match; start again")
    if error:
        raise ApiError(400, "provider_error", "the provider did not complete sign-in", {"error": error[:100]})
    if not code:
        raise ApiError(400, "missing_code", "authorization code missing")
    link_uid = uuid.UUID(flow["u"]) if flow.get("u") else None
    if link_uid is not None and (principal is None or principal.user.id != link_uid):
        raise ApiError(401, "unauthenticated", "the account that started linking is no longer signed in")
    try:
        tokens = p.exchange(_redirect_uri(provider), code, flow["v"])
        if not isinstance(tokens.get("id_token"), str):
            raise OIDCError("invalid_id_token", "provider returned no ID token")
        identity = p.identity(p.verify_id_token(tokens["id_token"], flow["n"]))
    except OIDCError as exc:
        raise ApiError(exc.status, exc.code, exc.message)
    try:
        return accounts.complete_sso(db, identity, link_uid)
    except IntegrityError:  # concurrent first sign-in for the same subject or email
        db.rollback()
        raise ApiError(409, "sign_in_conflict", "sign-in raced with another request; try again")
