"""Request dependencies: DB session, authenticated principal, tenant context
and role checks (Section 05 "Authorization and ownership").

* The principal comes from the server-side session named by the HttpOnly
  session cookie. Unsafe methods must echo the session's CSRF token in
  ``X-CSRF-Token`` (synchronizer token pattern).
* The tenant comes from the path, and is only accepted when the principal
  holds an active membership in it. org_id is never read from a body.
  Non-members get 404, so other tenants' existence is not revealed.
* Members whose role is too low get 403.
* Members suspended by a downgrade keep read access (as Viewers) until the
  subscription's ``grace_until``; afterwards, and for any change, 403
  ``membership_suspended``. They are never deleted.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_core.db import session_factory
from comi_core.models import (
    AuditLog, AuthSession, Membership, Organization, Role, Subscription, User, utcnow,
)
from comi_api.errors import ApiError, forbidden, not_found
from comi_api.security import CSRF_HEADER, SESSION_COOKIE, same, token_digest

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

OWNER, ADMIN, ANALYST, VIEWER = (r.value for r in (Role.owner, Role.admin, Role.analyst, Role.viewer))
ALL_ROLES = (OWNER, ADMIN, ANALYST, VIEWER)
MANAGE_TEAM = (OWNER, ADMIN)
MANAGE_COMPETITORS = (OWNER, ADMIN)
# Spec: "Analyst: manage watches and reports if granted". No per-member grant
# exists yet, so the Analyst role itself is the grant (see README).
MANAGE_WATCHES = (OWNER, ADMIN, ANALYST)


def get_session() -> Iterator[Session]:
    session = session_factory()()
    try:
        yield session
    finally:
        session.close()


@dataclass
class Principal:
    user: User
    auth: AuthSession


def resolve_session(db: Session, token: str | None) -> tuple[AuthSession, User] | None:
    if not token:
        return None
    row = db.execute(
        select(AuthSession, User)
        .join(User, User.id == AuthSession.user_id)
        .where(
            AuthSession.token_hash == token_digest(token),
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > utcnow(),
            User.status == "active",
        )
    ).first()
    return (row[0], row[1]) if row else None


def csrf_ok(request: Request, auth: AuthSession) -> bool:
    return request.method in SAFE_METHODS or same(request.headers.get(CSRF_HEADER, ""), auth.csrf_token)


def optional_principal(request: Request, db: Session = Depends(get_session)) -> Principal | None:
    found = resolve_session(db, request.cookies.get(SESSION_COOKIE))
    return Principal(user=found[1], auth=found[0]) if found else None


def get_principal(request: Request, db: Session = Depends(get_session)) -> Principal:
    found = resolve_session(db, request.cookies.get(SESSION_COOKIE))
    if found is None:
        raise ApiError(401, "unauthenticated", "sign in required")
    auth, user = found
    if not csrf_ok(request, auth):
        raise ApiError(403, "csrf_failed", "missing or invalid X-CSRF-Token header")
    return Principal(user=user, auth=auth)


@dataclass
class OrgContext:
    principal: Principal
    org: Organization
    membership: Membership
    read_only: bool = False  # suspended member within the grace period

    @property
    def user_id(self) -> uuid.UUID:
        return self.principal.user.id

    @property
    def org_id(self) -> uuid.UUID:
        return self.org.id

    @property
    def role(self) -> str:
        return VIEWER if self.read_only else self.membership.role


def in_grace(db: Session, org_id: uuid.UUID) -> bool:
    grace = db.execute(
        select(Subscription.grace_until).where(Subscription.org_id == org_id)
        .order_by(Subscription.current_period_start.desc()).limit(1)
    ).scalar()
    return grace is not None and grace > utcnow()


def org_context(
    org_id: uuid.UUID, request: Request, principal: Principal = Depends(get_principal),
    db: Session = Depends(get_session),
) -> OrgContext:
    row = db.execute(
        select(Organization, Membership)
        .join(Membership, Membership.org_id == Organization.id)
        .where(
            Organization.id == org_id,
            Organization.status == "active",
            Membership.user_id == principal.user.id,
            Membership.status.in_(("active", "suspended")),
        )
    ).first()
    if row is None:
        raise not_found("organization")
    org, membership = row[0], row[1]
    if membership.status == "suspended":
        if request.method not in SAFE_METHODS or not in_grace(db, org.id):
            raise ApiError(403, "membership_suspended",
                           "your membership is suspended after a plan change; ask an owner to reactivate it")
        return OrgContext(principal=principal, org=org, membership=membership, read_only=True)
    return OrgContext(principal=principal, org=org, membership=membership)


def require(*roles: str) -> Callable[[OrgContext], OrgContext]:
    allowed = frozenset(roles)

    def check(ctx: OrgContext = Depends(org_context)) -> OrgContext:
        if ctx.role not in allowed:
            raise forbidden()
        return ctx

    return check


def lock_org(db: Session, org_id: uuid.UUID) -> None:
    """Serialize entitlement checks per organization (same row lock that
    comi_worker.quota.reserve takes)."""
    db.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())


def audit(
    db: Session,
    request: Request,
    action: str,
    *,
    actor_user_id: uuid.UUID | None,
    org_id: uuid.UUID | None = None,
    target: Any = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Append an audit entry in the caller's transaction."""
    db.add(AuditLog(
        org_id=org_id, actor_user_id=actor_user_id, action=action,
        target=None if target is None else str(target),
        details={**(details or {}), "request_id": getattr(request.state, "request_id", None)},
    ))
