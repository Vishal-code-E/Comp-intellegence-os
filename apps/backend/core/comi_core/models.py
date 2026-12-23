"""Persistent data model (spec Section 05).

Conventions: UUID primary keys, timezone-aware UTC timestamps, status columns
constrained by CHECK, money as integer minor units or fixed-point Numeric.
Observations and ledgers are append-only (enforced by DB triggers in the
initial migration).
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _ts(nullable: bool = False, default: bool = True) -> Mapped[Any]:
    return mapped_column(
        DateTime(timezone=True),
        nullable=nullable,
        default=utcnow if default else None,
        server_default=text("now()") if default else None,
    )


def _fk(target: str, nullable: bool = False, ondelete: str = "CASCADE") -> Mapped[Any]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), nullable=nullable, index=True
    )


def _enum_check(column: str, enum_cls: type[enum.Enum], name: str | None = None) -> CheckConstraint:
    values = ", ".join(f"'{m.value}'" for m in enum_cls)
    return CheckConstraint(f"{column} IN ({values})", name=name or f"{column}_valid")


# ---------------------------------------------------------------- enums


class Role(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    analyst = "analyst"
    viewer = "viewer"


class MembershipStatus(str, enum.Enum):
    active = "active"
    suspended = "suspended"
    removed = "removed"


class InvitationStatus(str, enum.Enum):
    pending = "pending"
    accepted = "accepted"
    revoked = "revoked"
    expired = "expired"


class SubscriptionStatus(str, enum.Enum):
    trialing = "trialing"
    active = "active"
    past_due = "past_due"
    canceled = "canceled"
    paused = "paused"


class PolicyStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    disallowed = "disallowed"  # robots.txt or site policy says no
    blocked = "blocked"  # explicit blocking / CAPTCHA observed
    unsupported = "unsupported"  # e.g. needs login or unsupported content
    paused = "paused"  # stopped by platform staff (operator console)


class SourceHealth(str, enum.Enum):
    unknown = "unknown"
    healthy = "healthy"
    degraded = "degraded"  # transient failures or incomplete extraction
    failing = "failing"  # circuit breaker open
    stopped = "stopped"  # policy stop, no bypass


class RenderProfile(str, enum.Enum):
    http = "http"
    browser = "browser"


class WatchStatus(str, enum.Enum):
    baseline_pending = "baseline_pending"
    active = "active"
    paused = "paused"
    blocked = "blocked"
    stale = "stale"
    failed = "failed"
    quota_exhausted = "quota_exhausted"
    archived = "archived"


class FetchStatus(str, enum.Enum):
    leased = "leased"
    succeeded = "succeeded"
    not_modified = "not_modified"
    failed = "failed"  # transient / service-side, retries exhausted
    blocked = "blocked"
    disallowed = "disallowed"
    rejected = "rejected"  # URL safety (SSRF) rejection


class ObservationStatus(str, enum.Enum):
    complete = "complete"
    partial = "partial"
    empty = "empty"


class ChangeType(str, enum.Enum):
    price_increase = "price_increase"
    price_decrease = "price_decrease"
    plan_added = "plan_added"
    plan_removed = "plan_removed"
    packaging_change = "packaging_change"
    feature_change = "feature_change"
    trial_change = "trial_change"
    release = "release"


class ConfirmationState(str, enum.Enum):
    pending = "pending"
    confirmed = "confirmed"
    dismissed = "dismissed"


class DeliveryStatus(str, enum.Enum):
    pending = "pending"
    delivered = "delivered"
    failed = "failed"


class ReservationStatus(str, enum.Enum):
    reserved = "reserved"
    committed = "committed"
    released = "released"


class OutboxStatus(str, enum.Enum):
    pending = "pending"
    sent = "sent"
    failed = "failed"
    dead = "dead"


# ------------------------------------------------- tenancy and identity


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (CheckConstraint("status IN ('active', 'suspended', 'deleted')", name="status_valid"),)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _pk()
    # Stored lower-cased. A user is reachable by email only once it is verified
    # (own verification link, or an OIDC provider that asserts verification).
    email: Mapped[str] = mapped_column(String(320), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    # argon2id hash; NULL for accounts created by SSO (no password).
    password_hash: Mapped[str | None] = mapped_column(Text)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Platform staff (operator console). Granted only by an operator, never via the API.
    is_staff: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = _ts()
    # "deleted": the account was deleted by its owner and its personal data anonymized.
    __table_args__ = (CheckConstraint("status IN ('active', 'disabled', 'deleted')", name="status_valid"),)


class UserIdentity(Base):
    """External sign-in identity (OIDC). Matched on (provider, subject), never
    on email; at most one identity per provider per user."""

    __tablename__ = "user_identities"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    provider: Mapped[str] = mapped_column(String(40))
    provider_subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320))
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = _ts()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("provider", "provider_subject", name="uq_user_identities_provider_subject"),
        UniqueConstraint("user_id", "provider", name="uq_user_identities_user_provider"),
    )


class AuthSession(Base):
    """Server-side login session. The cookie carries a random token; only its
    SHA-256 is stored, so a database read does not yield usable cookies."""

    __tablename__ = "auth_sessions"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(40))  # password | google | microsoft
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(400))
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IdempotencyKey(Base):
    """Stored outcome of a mutation keyed by (user, Idempotency-Key)."""

    __tablename__ = "idempotency_keys"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    key: Mapped[str] = mapped_column(String(200))
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(Text)
    request_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int | None] = mapped_column(Integer)
    response_body: Mapped[Any | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_idempotency_keys_user_key"),)


class Membership(Base):
    __tablename__ = "memberships"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    role: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    # Why a membership is suspended (e.g. "downgrade:<plan change id>").
    status_reason: Mapped[str | None] = mapped_column(Text)
    # The member's choice to get this workspace's weekly brief by email.
    weekly_brief: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_memberships_org_user"),
        _enum_check("role", Role),
        _enum_check("status", MembershipStatus),
    )


class Invitation(Base):
    """Pending invitations reserve a seat until accepted, revoked or expired."""

    __tablename__ = "invitations"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    invited_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL")
    # SHA-256 of the emailed acceptance token.
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    accepted_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        _enum_check("role", Role),
        _enum_check("status", InvitationStatus),
        Index(
            "uq_invitations_pending_org_email",
            "org_id",
            "email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )


# ------------------------------------------------ plans and entitlements


class Plan(Base):
    """Versioned plan definition, independent of payment-provider price IDs."""

    __tablename__ = "plans"
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(80))
    price_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="USD", server_default="USD")
    seats: Mapped[int] = mapped_column(Integer)
    competitors: Mapped[int] = mapped_column(Integer)
    active_pages: Mapped[int] = mapped_column(Integer)
    checks_per_cycle: Mapped[int] = mapped_column(Integer)
    min_interval_seconds: Mapped[int] = mapped_column(Integer)
    history_days: Mapped[int] = mapped_column(Integer)
    weekly_digest: Mapped[bool] = mapped_column(Boolean, default=True)
    csv_export: Mapped[bool] = mapped_column(Boolean, default=False)
    white_label: Mapped[bool] = mapped_column(Boolean, default=False)
    # Separately measured browser-rendering ceiling per cycle (Section 06).
    # A finite number for every plan: rendering is never unlimited.
    browser_seconds_per_cycle: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("code", "version", name="uq_plans_code_version"),)


class Addon(Base):
    """Versioned add-on definition. One unit grants ``units`` of ``metric``
    (e.g. page slots add active pages only, never checks)."""

    __tablename__ = "addons"
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(80))
    metric: Mapped[str] = mapped_column(String(40))
    units: Mapped[int] = mapped_column(Integer)
    price_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="USD", server_default="USD")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        UniqueConstraint("code", "version", name="uq_addons_code_version"),
        CheckConstraint("units > 0 AND price_minor >= 0", name="positive"),
    )


class ProviderPrice(Base):
    """Maps a payment provider's price ID to a plan or add-on version, so
    entitlements stay independent of provider price IDs."""

    __tablename__ = "provider_prices"
    id: Mapped[uuid.UUID] = _pk()
    provider: Mapped[str] = mapped_column(String(40))
    provider_price_id: Mapped[str] = mapped_column(String(200))
    plan_id: Mapped[uuid.UUID | None] = _fk("plans.id", nullable=True, ondelete="RESTRICT")
    addon_id: Mapped[uuid.UUID | None] = _fk("addons.id", nullable=True, ondelete="RESTRICT")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        UniqueConstraint("provider", "provider_price_id", name="uq_provider_prices_provider_price"),
        CheckConstraint("(plan_id IS NULL) <> (addon_id IS NULL)", name="one_target"),
    )


class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    plan_id: Mapped[uuid.UUID] = _fk("plans.id", ondelete="RESTRICT")
    provider: Mapped[str | None] = mapped_column(String(40))
    provider_customer_id: Mapped[str | None] = mapped_column(String(200))
    provider_subscription_id: Mapped[str | None] = mapped_column(String(200), unique=True)
    status: Mapped[str] = mapped_column(String(20))
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Members suspended by a downgrade keep read access until this time.
    grace_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Billing provider state. ``provider_synced_at`` is the time of the newest
    # provider state applied; older webhook deliveries are ignored, so events
    # may arrive in any order.
    provider_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Provider schedule that switches to a lower plan at the cycle end.
    provider_schedule_id: Mapped[str | None] = mapped_column(String(200))
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # First failure of the oldest unpaid renewal invoice, and the end of the
    # payment grace period; after it new checks pause (reads stay available).
    payment_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payment_grace_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Opening time of the oldest chargeback that is open or lost on this
    # subscription's payments (derived from billing_disputes); while set, new
    # checks pause and nothing more can be bought on the subscription.
    disputed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the end of a trial without a subscription was recorded (audit and
    # email). Whether checks are paused follows from the period end itself.
    trial_ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (_enum_check("status", SubscriptionStatus),)


class PlanChangeStatus(str, enum.Enum):
    scheduled = "scheduled"
    applied = "applied"
    canceled = "canceled"


class PlanChange(Base):
    """A plan change scheduled for a cycle boundary (downgrades take effect
    at cycle end). ``keep_*`` hold the user's selection; NULL means the
    disclosed deterministic rule decides. ``result`` records what was
    paused, suspended or revoked when applied."""

    __tablename__ = "plan_changes"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    subscription_id: Mapped[uuid.UUID] = _fk("subscriptions.id")
    from_plan_id: Mapped[uuid.UUID] = _fk("plans.id", ondelete="RESTRICT")
    to_plan_id: Mapped[uuid.UUID] = _fk("plans.id", ondelete="RESTRICT")
    requested_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL")
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="scheduled", server_default="scheduled")
    keep_watch_ids: Mapped[list[str] | None] = mapped_column(JSONB)
    keep_member_ids: Mapped[list[str] | None] = mapped_column(JSONB)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        _enum_check("status", PlanChangeStatus),
        Index("uq_plan_changes_scheduled_org", "org_id", unique=True,
              postgresql_where=text("status = 'scheduled'")),
    )


class Entitlement(Base):
    """Effective limit per org and metric (plan base or add-on)."""

    __tablename__ = "entitlements"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    subscription_id: Mapped[uuid.UUID | None] = _fk("subscriptions.id", nullable=True)
    metric: Mapped[str] = mapped_column(String(40))
    limit_value: Mapped[int] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(20), default="plan")
    # Add-on rows: which add-on version and how many units were bought.
    addon_id: Mapped[uuid.UUID | None] = _fk("addons.id", nullable=True, ondelete="RESTRICT")
    quantity: Mapped[int | None] = mapped_column(Integer)
    effective_from: Mapped[datetime] = _ts()
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("source IN ('plan', 'addon', 'override')", name="source_valid"),
        CheckConstraint("source <> 'addon' OR (addon_id IS NOT NULL AND quantity > 0)", name="addon_ref"),
        Index("ix_entitlements_org_metric", "org_id", "metric", "effective_from"),
    )


class UsageAlert(Base):
    """A quota threshold crossed in a cycle. Unique per (org, period, metric,
    threshold), so each alert is stored and delivered once per cycle."""

    __tablename__ = "usage_alerts"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    period: Mapped[str] = mapped_column(String(20))
    metric: Mapped[str] = mapped_column(String(40))
    threshold_pct: Mapped[int] = mapped_column(Integer)
    used: Mapped[int] = mapped_column(BigInteger)
    limit_value: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        UniqueConstraint("org_id", "period", "metric", "threshold_pct", name="uq_usage_alerts_once"),
    )


# --------------------------------------------- competitors and watches


class Competitor(Base):
    __tablename__ = "competitors"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    name: Mapped[str] = mapped_column(String(200))
    website: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (CheckConstraint("status IN ('active', 'archived')", name="status_valid"),)


class DiscoveryJob(Base):
    __tablename__ = "discovery_jobs"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    competitor_id: Mapped[uuid.UUID] = _fk("competitors.id")
    website: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued")
    reason: Mapped[str | None] = mapped_column(Text)
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default=text("'[]'"))
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_discovery_jobs_org_comp_created", "org_id", "competitor_id", "created_at"),)


class PublicSource(Base):
    """Shared, tenant-neutral collection target. Unique by compatible source key."""

    __tablename__ = "public_sources"
    id: Mapped[uuid.UUID] = _pk()
    source_key: Mapped[str] = mapped_column(String(64), unique=True)
    canonical_url: Mapped[str] = mapped_column(Text)
    host: Mapped[str] = mapped_column(String(255), index=True)
    locale: Mapped[str] = mapped_column(String(20), default="", server_default="")
    region: Mapped[str] = mapped_column(String(20), default="", server_default="")
    render_profile: Mapped[str] = mapped_column(String(20), default="http", server_default="http")
    extractor_version: Mapped[str] = mapped_column(String(40))
    adapter: Mapped[str] = mapped_column(String(40), default="pricing", server_default="pricing")
    policy_status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    policy_reason: Mapped[str | None] = mapped_column(Text)
    robots_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    health_status: Mapped[str] = mapped_column(String(20), default="unknown", server_default="unknown")
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    circuit_open_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    etag: Mapped[str | None] = mapped_column(Text)
    last_modified: Mapped[str | None] = mapped_column(Text)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    baseline_observation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    latest_observation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Confirmation state: normalized hash of a differing observation and how
    # many consecutive checks have seen it (MON-07).
    candidate_hash: Mapped[str | None] = mapped_column(String(64))
    candidate_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Per-source cost guardrail (US cents per UTC day); NULL uses
    # COMI_SOURCE_DAILY_COST_CAP_MINOR. Enforced for browser rendering.
    cost_cap_minor_per_day: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        _enum_check("policy_status", PolicyStatus),
        _enum_check("health_status", SourceHealth),
        _enum_check("render_profile", RenderProfile),
    )


class Watch(Base):
    __tablename__ = "watches"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    competitor_id: Mapped[uuid.UUID] = _fk("competitors.id")
    source_id: Mapped[uuid.UUID] = _fk("public_sources.id", ondelete="RESTRICT")
    render_profile: Mapped[str] = mapped_column(String(20), default="http", server_default="http")
    rendered: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    render_status: Mapped[str | None] = mapped_column(String(40))
    interval_seconds: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(30), default="baseline_pending", server_default="baseline_pending"
    )
    status_reason: Mapped[str | None] = mapped_column(Text)
    next_due_at: Mapped[datetime] = _ts()
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        _enum_check("status", WatchStatus),
        _enum_check("render_profile", RenderProfile),
        CheckConstraint("interval_seconds >= 3600", name="interval_min"),
        Index(
            "uq_watches_active_org_source_profile",
            "org_id",
            "source_id",
            "render_profile",
            unique=True,
            postgresql_where=text("status <> 'archived'"),
        ),
        Index("ix_watches_due", "status", "next_due_at"),
    )


# ------------------------------------------------ collection and evidence


class FetchRun(Base):
    """One physical unit of collection work. Unique per (source, slot)."""

    __tablename__ = "fetch_runs"
    id: Mapped[uuid.UUID] = _pk()
    source_id: Mapped[uuid.UUID] = _fk("public_sources.id")
    slot_key: Mapped[str] = mapped_column(String(80))
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(20), default="leased", server_default="leased")
    lease_owner: Mapped[str | None] = mapped_column(String(120))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    http_status: Mapped[int | None] = mapped_column(Integer)
    bytes: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    browser_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    render_run_id: Mapped[uuid.UUID | None] = _fk("fetch_runs.id", nullable=True, ondelete="SET NULL")
    http_requests: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(14, 8), default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = _ts()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("source_id", "slot_key", name="uq_fetch_runs_source_slot"),
        _enum_check("status", FetchStatus),
    )


class Observation(Base):
    """Immutable normalized capture of a source (append-only)."""

    __tablename__ = "observations"
    id: Mapped[uuid.UUID] = _pk()
    source_id: Mapped[uuid.UUID] = _fk("public_sources.id")
    fetch_run_id: Mapped[uuid.UUID] = _fk("fetch_runs.id", ondelete="RESTRICT")
    content_hash: Mapped[str] = mapped_column(String(64))
    normalized_hash: Mapped[str] = mapped_column(String(64), index=True)
    parser_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))
    field_count: Mapped[int] = mapped_column(Integer)
    evidence_ref: Mapped[str | None] = mapped_column(Text)
    captured_at: Mapped[datetime] = _ts()
    __table_args__ = (_enum_check("status", ObservationStatus),)


class ExtractedField(Base):
    __tablename__ = "extracted_fields"
    id: Mapped[uuid.UUID] = _pk()
    observation_id: Mapped[uuid.UUID] = _fk("observations.id")
    field_key: Mapped[str] = mapped_column(String(300))
    plan_key: Mapped[str] = mapped_column(String(120))
    plan_name: Mapped[str] = mapped_column(String(200))
    raw_value: Mapped[str] = mapped_column(Text)
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    billing_period: Mapped[str] = mapped_column(String(20))
    pricing_unit: Mapped[str] = mapped_column(String(40))
    region: Mapped[str] = mapped_column(String(20), default="", server_default="")
    normalized: Mapped[dict[str, Any]] = mapped_column(JSONB)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    evidence_location: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(40))
    __table_args__ = (UniqueConstraint("observation_id", "field_key", name="uq_extracted_fields_obs_key"),)


# ------------------------------------------------ events and delivery


class ChangeEvent(Base):
    __tablename__ = "change_events"
    id: Mapped[uuid.UUID] = _pk()
    source_id: Mapped[uuid.UUID] = _fk("public_sources.id")
    old_observation_id: Mapped[uuid.UUID] = _fk("observations.id", ondelete="RESTRICT")
    new_observation_id: Mapped[uuid.UUID] = _fk("observations.id", ondelete="RESTRICT")
    last_seen_observation_id: Mapped[uuid.UUID] = _fk("observations.id", ondelete="RESTRICT")
    event_type: Mapped[str] = mapped_column(String(30))
    field_key: Mapped[str] = mapped_column(String(300))
    old_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    new_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    confirmation_state: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    confirmations: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    first_seen_at: Mapped[datetime] = _ts()
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        _enum_check("event_type", ChangeType),
        _enum_check("confirmation_state", ConfirmationState),
        Index(
            "uq_change_events_open_candidate",
            "source_id",
            "field_key",
            unique=True,
            postgresql_where=text("confirmation_state = 'pending'"),
        ),
    )


class Delivery(Base):
    __tablename__ = "deliveries"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    watch_id: Mapped[uuid.UUID] = _fk("watches.id")
    event_id: Mapped[uuid.UUID] = _fk("change_events.id")
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    created_at: Mapped[datetime] = _ts()
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("watch_id", "event_id", name="uq_deliveries_watch_event"),
        _enum_check("status", DeliveryStatus),
    )


class SavedEvent(Base):
    """A feed item a member saved for later. Personal: each member sees their
    own saves, scoped to one organization."""

    __tablename__ = "saved_events"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    delivery_id: Mapped[uuid.UUID] = _fk("deliveries.id")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", "delivery_id", name="uq_saved_events_org_user_delivery"),
    )


# ------------------------------------------- quotas, usage and resources


class QuotaReservation(Base):
    __tablename__ = "quota_reservations"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    period: Mapped[str] = mapped_column(String(20))
    logical_check_id: Mapped[str] = mapped_column(String(200), unique=True)
    watch_id: Mapped[uuid.UUID | None] = _fk("watches.id", nullable=True, ondelete="SET NULL")
    fetch_run_id: Mapped[uuid.UUID | None] = _fk("fetch_runs.id", nullable=True, ondelete="SET NULL")
    metric: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="reserved", server_default="reserved")
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()
    __table_args__ = (
        _enum_check("status", ReservationStatus),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index("ix_quota_reservations_org_period", "org_id", "period", "metric", "status"),
    )


class UsageLedger(Base):
    """Immutable logical usage entries (append-only)."""

    __tablename__ = "usage_ledger"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    period: Mapped[str] = mapped_column(String(20))
    metric: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[int] = mapped_column(Integer)
    logical_check_id: Mapped[str | None] = mapped_column(String(200))
    reservation_id: Mapped[uuid.UUID | None] = _fk("quota_reservations.id", nullable=True, ondelete="SET NULL")
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = _ts()


class RateCard(Base):
    """Versioned unit costs used for estimated resource cost."""

    __tablename__ = "rate_cards"
    id: Mapped[uuid.UUID] = _pk()
    version: Mapped[str] = mapped_column(String(40))
    resource: Mapped[str] = mapped_column(String(40))
    unit: Mapped[str] = mapped_column(String(20))
    unit_cost_usd: Mapped[Decimal] = mapped_column(Numeric(18, 12))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("version", "resource", name="uq_rate_cards_version_resource"),)


class ResourceLedger(Base):
    """Immutable physical resource consumption per fetch run (append-only)."""

    __tablename__ = "resource_ledger"
    id: Mapped[uuid.UUID] = _pk()
    fetch_run_id: Mapped[uuid.UUID] = _fk("fetch_runs.id", ondelete="RESTRICT")
    resource: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 4))
    rate_version: Mapped[str] = mapped_column(String(40))
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(14, 8))
    actual_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 8))
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = _ts()


class CostAllocation(Base):
    """Equal-share split of a fetch run's cost across served orgs.
    org_id NULL means unallocated overhead (e.g. retries, no subscribers)."""

    __tablename__ = "cost_allocations"
    id: Mapped[uuid.UUID] = _pk()
    fetch_run_id: Mapped[uuid.UUID] = _fk("fetch_runs.id", ondelete="RESTRICT")
    org_id: Mapped[uuid.UUID | None] = _fk("organizations.id", nullable=True, ondelete="SET NULL")
    rule: Mapped[str] = mapped_column(String(40), default="equal_share_v1")
    amount_usd: Mapped[Decimal] = mapped_column(Numeric(14, 8))
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        Index(
            "uq_cost_allocations_run_org",
            "fetch_run_id",
            text("coalesce(org_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            unique=True,
        ),
    )


# ----------------------------------------- billing, outbox and audit


class BillingEvent(Base):
    """A signature-verified provider webhook, stored as received before it is
    processed. Unique per provider event ID, so a redelivery is processed
    at most once; ``failed`` events are retried."""

    __tablename__ = "billing_events"
    id: Mapped[uuid.UUID] = _pk()
    provider: Mapped[str] = mapped_column(String(40))
    provider_event_id: Mapped[str] = mapped_column(String(200))
    event_type: Mapped[str] = mapped_column(String(80))
    payload_ref: Mapped[str | None] = mapped_column(Text)
    # The verified event body (provider events carry no card data).
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    event_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    org_id: Mapped[uuid.UUID | None] = _fk("organizations.id", nullable=True, ondelete="SET NULL")
    status: Mapped[str] = mapped_column(String(20), default="received", server_default="received")
    outcome: Mapped[str | None] = mapped_column(String(80))
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    received_at: Mapped[datetime] = _ts()
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("provider", "provider_event_id", name="uq_billing_events_provider_event"),
        CheckConstraint("status IN ('received', 'processed', 'failed', 'ignored')", name="status_valid"),
    )


class BillingCheckout(Base):
    """A provider-hosted checkout we started: which org, who asked, and what
    was being bought. The provider's completion event is matched to it."""

    __tablename__ = "billing_checkouts"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    provider: Mapped[str] = mapped_column(String(40))
    provider_session_id: Mapped[str | None] = mapped_column(String(200), unique=True)
    plan_id: Mapped[uuid.UUID] = _fk("plans.id", ondelete="RESTRICT")
    addons: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    requested_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL")
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open")
    created_at: Mapped[datetime] = _ts()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (CheckConstraint("status IN ('open', 'completed', 'expired')", name="status_valid"),)


class BillingInvoice(Base):
    """Provider invoice state, kept per invoice so payment events can arrive
    in any order: ``paid`` is final. Amounts are integer minor units;
    ``revenue_minor`` excludes tax. Used for dunning and gross margin."""

    __tablename__ = "billing_invoices"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    provider: Mapped[str] = mapped_column(String(40))
    provider_invoice_id: Mapped[str] = mapped_column(String(200))
    provider_subscription_id: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20))
    currency: Mapped[str] = mapped_column(String(3))
    amount_due_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    amount_paid_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    # Refunded so far; revenue_minor is net of it and of lost disputes.
    refunded_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    revenue_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    billing_reason: Mapped[str | None] = mapped_column(String(40))
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invoice_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    first_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = _ts()
    __table_args__ = (
        UniqueConstraint("provider", "provider_invoice_id", name="uq_billing_invoices_provider_invoice"),
        CheckConstraint("status IN ('open', 'failed', 'paid', 'void')", name="status_valid"),
        CheckConstraint("amount_due_minor >= 0 AND amount_paid_minor >= 0", name="amounts_nonnegative"),
    )


class BillingDispute(Base):
    """A chargeback (or bank inquiry) on one of our invoices, kept as the
    provider's latest state of it."""

    __tablename__ = "billing_disputes"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    provider: Mapped[str] = mapped_column(String(40))
    provider_dispute_id: Mapped[str] = mapped_column(String(200))
    provider_invoice_id: Mapped[str] = mapped_column(String(200))
    provider_subscription_id: Mapped[str | None] = mapped_column(String(200))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    reason: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(40))  # the provider's status, as sent
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("provider", "provider_dispute_id", name="uq_billing_disputes_provider_dispute"),
    )


class Outbox(Base):
    __tablename__ = "outbox"
    id: Mapped[uuid.UUID] = _pk()
    topic: Mapped[str] = mapped_column(String(80))
    dedup_key: Mapped[str] = mapped_column(String(200), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    available_at: Mapped[datetime] = _ts()
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (
        _enum_check("status", OutboxStatus),
        Index("ix_outbox_pending", "status", "available_at"),
    )


class Notification(Base):
    """In-app notification for one member of one organization (bell in the
    app). Fanned out from outbox rows, so it works without an email provider."""

    __tablename__ = "notifications"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    kind: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(Text)
    dedup_key: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = _ts()
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("user_id", "dedup_key", name="uq_notifications_user_dedup"),
        Index("ix_notifications_user_org_created", "user_id", "org_id", "created_at"),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = _pk()
    org_id: Mapped[uuid.UUID | None] = _fk("organizations.id", nullable=True, ondelete="SET NULL")
    actor_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True, ondelete="SET NULL")
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_audit_logs_org_created", "org_id", "created_at"),)


APPEND_ONLY_TABLES = ("observations", "extracted_fields", "usage_ledger", "resource_ledger")
