"""Accounts: sessions, email verification and SSO account linking.

Linking rules (identities are matched on (provider, subject), never on
email alone):

1. Known (provider, subject): sign in as its user.
2. Signed-in user explicitly linking: attach to that user.
3. Unknown subject, and a user already has the email:
   * auto-link only when the provider marks the email verified AND the
     existing account's email is verified (otherwise an attacker could
     pre-register a victim's address and inherit their SSO sign-ins);
   * otherwise 409, and the user must sign in with the existing method and
     link from there.
4. Unknown subject, unused email: create a passwordless user, but only from
   a provider-verified email (an unverified one could squat an address).
A user has at most one identity per provider.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_core.models import AuthSession, Outbox, User, UserIdentity, utcnow
from comi_core.settings import get_settings
from comi_worker import mail
from comi_api.errors import ApiError
from comi_api.oidc import VerifiedIdentity
from comi_api.ratelimit import client_ip
from comi_api.security import SESSION_COOKIE, new_token, sign, token_digest, unsign

VERIFY_SALT = "comi.verify-email"


def create_session(db: Session, user: User, method: str, request: Request) -> tuple[str, AuthSession]:
    token = new_token()
    auth = AuthSession(
        user_id=user.id, token_hash=token_digest(token), csrf_token=new_token(24), method=method,
        ip=client_ip(request)[:64], user_agent=(request.headers.get("user-agent") or "")[:400] or None,
        expires_at=utcnow() + timedelta(hours=get_settings().session_ttl_hours),
    )
    db.add(auth)
    db.flush()
    return token, auth


def set_session_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(SESSION_COOKIE, token, max_age=s.session_ttl_hours * 3600, path="/",
                        httponly=True, secure=s.cookie_secure, samesite="lax")


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=get_settings().cookie_secure,
                           samesite="lax")


def find_user_by_email(db: Session, email: str) -> User | None:
    return db.execute(select(User).where(User.email == email)).scalar_one_or_none()


def queue_verification_email(db: Session, user: User) -> None:
    """Emails go through the transactional outbox (relay is a placeholder)."""
    token = sign(VERIFY_SALT, {"uid": str(user.id), "email": user.email})
    db.add(Outbox(
        topic="auth.verify_email", dedup_key=f"verify-email:{user.id}:{uuid.uuid4().hex}",
        payload={"user_id": str(user.id), "email": user.email, "token": token,
                 **mail.verify_email(user.email, token, get_settings().email_verify_ttl_hours)},
    ))


def verify_email_token(db: Session, token: str) -> User:
    data = unsign(VERIFY_SALT, token, get_settings().email_verify_ttl_hours * 3600)
    user = db.get(User, uuid.UUID(data["uid"])) if data and "uid" in data else None
    if user is None or data is None or user.email != data.get("email"):
        raise ApiError(400, "invalid_token", "verification link is invalid or expired")
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    return user


def _identity_for_provider(db: Session, user_id: uuid.UUID, provider: str) -> UserIdentity | None:
    return db.execute(
        select(UserIdentity).where(UserIdentity.user_id == user_id, UserIdentity.provider == provider)
    ).scalar_one_or_none()


def _attach(db: Session, user: User, ident: VerifiedIdentity) -> UserIdentity:
    if _identity_for_provider(db, user.id, ident.provider) is not None:
        raise ApiError(409, "identity_conflict",
                       f"this account is already linked to a different {ident.provider} identity")
    row = UserIdentity(user_id=user.id, provider=ident.provider, provider_subject=ident.subject,
                       email=ident.email, email_verified=ident.email_verified, last_login_at=utcnow())
    db.add(row)
    db.flush()
    return row


def _active(user: User | None) -> User:
    if user is None or user.status != "active":
        raise ApiError(403, "account_disabled", "this account is disabled")
    return user


def complete_sso(db: Session, ident: VerifiedIdentity, link_user_id: uuid.UUID | None) -> tuple[User, str]:
    """Apply the linking rules. Returns (user, outcome) where outcome is one of
    login, linked, auto_linked, created."""
    now = utcnow()
    known = db.execute(
        select(UserIdentity).where(
            UserIdentity.provider == ident.provider, UserIdentity.provider_subject == ident.subject
        ).with_for_update()
    ).scalar_one_or_none()
    if known is not None:
        if link_user_id is not None and link_user_id != known.user_id:
            raise ApiError(409, "identity_linked_elsewhere",
                           f"this {ident.provider} identity is linked to another account")
        user = _active(db.get(User, known.user_id))
        known.email, known.email_verified, known.last_login_at = ident.email, ident.email_verified, now
        return user, "login"

    if link_user_id is not None:
        user = _active(db.get(User, link_user_id))
        _attach(db, user, ident)
        return user, "linked"

    if not ident.email:
        raise ApiError(403, "email_missing", f"{ident.provider} did not return an email address")

    existing = find_user_by_email(db, ident.email)
    if existing is not None:
        if not ident.email_verified:
            raise ApiError(409, "account_exists_login_required",
                           "an account with this email exists; sign in with your existing method, "
                           f"then link {ident.provider} from your account")
        if existing.email_verified_at is None:
            raise ApiError(409, "account_exists_unverified",
                           "an account with this email exists but its email is not verified; verify it "
                           f"and sign in with your existing method, then link {ident.provider}")
        user = _active(existing)
        _attach(db, user, ident)
        return user, "auto_linked"

    if not ident.email_verified:
        raise ApiError(403, "email_not_verified",
                       f"{ident.provider} did not confirm this email address is verified")
    user = User(email=ident.email, display_name=ident.name, password_hash=None, email_verified_at=now)
    db.add(user)
    db.flush()
    _attach(db, user, ident)
    return user, "created"
