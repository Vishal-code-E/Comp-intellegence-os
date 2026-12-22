"""DEV-01 contracts: auth, organizations, members, invites, competitors,
watches, manual checks and the intelligence feed (spec Section 08).

Conventions shared by every tenant route:
* Errors use ``ErrorOut`` (code, message, request_id, details).
* 401 unauthenticated, 403 role restriction or CSRF failure, 404 missing or
  other tenant's resource, 409 entitlement / state conflict, 422 validation,
  429 rate limited.
* Mutations accept an ``Idempotency-Key`` header; a retry with the same key
  and body replays the first response (header ``idempotent-replayed: true``).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl

RoleName = Literal["owner", "admin", "analyst", "viewer"]
InvitableRole = Literal["admin", "analyst", "viewer"]
MembershipStatus = Literal["active", "suspended", "removed"]
InviteStatus = Literal["pending", "accepted", "revoked", "expired"]
CompetitorStatus = Literal["active", "archived"]
WatchStatus = Literal[
    "baseline_pending", "active", "paused", "blocked", "stale", "failed", "quota_exhausted", "archived"
]
ChangeType = Literal[
    "price_increase", "price_decrease", "plan_added", "plan_removed", "packaging_change",
    "feature_change", "trial_change", "release",
]
PageType = Literal["pricing", "product", "changelog"]
Provider = Literal["google", "microsoft"]

MIN_INTERVAL_S = 3600
MAX_INTERVAL_S = 30 * 86400


# ------------------------------------------------------------------ auth


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)
    display_name: str | None = Field(default=None, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class VerifyEmailIn(BaseModel):
    token: str = Field(min_length=1, max_length=2000)


class IdentityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    provider: str
    email: str | None
    email_verified: bool
    created_at: datetime


class MembershipSummary(BaseModel):
    org_id: uuid.UUID
    org_name: str
    role: RoleName
    status: MembershipStatus = "active"


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    email_verified: bool
    has_password: bool
    is_staff: bool = False  # may open the admin cost console
    identities: list[IdentityOut]
    memberships: list[MembershipSummary]
    # Echo in X-CSRF-Token on every POST/PATCH/PUT/DELETE.
    csrf_token: str


# ------------------------------------------------------- organizations


class OrgCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class PlanOut(BaseModel):
    code: str
    version: int
    name: str


class OrgLimits(BaseModel):
    seats: int | None
    competitors: int | None
    active_pages: int | None
    checks_per_cycle: int | None
    min_interval_seconds: int | None
    browser_seconds_per_cycle: int | None = None


class OrgUsage(BaseModel):
    seats_used: int  # active members + pending unexpired invites
    members: int
    pending_invites: int
    competitors: int  # active
    active_pages: int  # watches not paused or archived
    checks_used: int  # reserved + committed in the current period
    period: str


class OrgOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    role: RoleName  # caller's effective role
    created_at: datetime
    plan: PlanOut | None
    subscription_status: str | None
    current_period_end: datetime | None
    limits: OrgLimits
    usage: OrgUsage


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str | None
    role: RoleName
    status: MembershipStatus
    status_reason: str | None = None
    joined_at: datetime


class InviteCreate(BaseModel):
    email: EmailStr
    role: InvitableRole


class InviteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    role: RoleName
    status: InviteStatus
    expires_at: datetime
    created_at: datetime


class InviteAccept(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class InviteAccepted(BaseModel):
    org_id: uuid.UUID
    role: RoleName


# ---------------------------------------------------------- competitors


class CompetitorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    website: HttpUrl | None = None


class CompetitorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    website: HttpUrl | None = None
    # "archived" also archives the competitor's watches; "active" re-checks
    # the competitor limit.
    status: CompetitorStatus | None = None


class CompetitorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    website: str | None
    status: CompetitorStatus
    created_at: datetime


# -------------------------------------------------------------- watches


class WatchCreate(BaseModel):
    competitor_id: uuid.UUID
    url: str = Field(min_length=1, max_length=2048)
    # What to read from the page: prices, described features, or releases.
    page_type: PageType = "pricing"
    locale: str = Field(default="", max_length=20)
    region: str = Field(default="", max_length=20)
    # Defaults to the plan's minimum interval.
    interval_seconds: int | None = Field(default=None, ge=MIN_INTERVAL_S, le=MAX_INTERVAL_S)


class WatchUpdate(BaseModel):
    interval_seconds: int | None = Field(default=None, ge=MIN_INTERVAL_S, le=MAX_INTERVAL_S)
    # active = resume a paused watch; archived is final.
    status: Literal["active", "paused", "archived"] | None = None


# Outcome of the last check that needed JavaScript rendering, per watch.
RenderStatus = Literal[
    "rendered",
    "render_unavailable",  # renderer not configured, not reachable or busy (not charged)
    "render_timeout", "render_request_limit", "render_failed", "render_blocked", "render_interrupted",
    "render_content_unavailable",  # rendered, but nothing could be extracted
    "render_shared_slot_unavailable",  # another check rendered this page without this organization
    "no_browser_allowance", "browser_seconds_exhausted", "source_cost_cap_reached",
]


class WatchOut(BaseModel):
    id: uuid.UUID
    competitor_id: uuid.UUID
    source_id: uuid.UUID
    url: str
    page_type: PageType
    render_profile: str
    rendered: bool = False  # the last successful check used the browser renderer
    render_status: RenderStatus | None = None  # None: plain HTML was enough
    interval_seconds: int
    status: WatchStatus
    status_reason: str | None
    next_due_at: datetime
    last_checked_at: datetime | None
    last_success_at: datetime | None
    source_policy_status: str
    source_health_status: str
    created_at: datetime


class CheckAccepted(BaseModel):
    job_id: str
    watch_id: uuid.UUID
    logical_check_id: str
    reservation_id: uuid.UUID
    status: Literal["queued", "completed"]


# --------------------------------------------------------------- events


class EvidenceField(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    field_key: str
    plan_name: str
    raw_value: str
    amount_minor: int | None
    currency: str | None
    billing_period: str
    pricing_unit: str
    confidence: float
    evidence_location: str | None
    method: str


class EvidenceSide(BaseModel):
    observation_id: uuid.UUID
    captured_at: datetime
    parser_version: str
    evidence_ref: str | None
    field: EvidenceField | None  # None when the field is absent (plan added/removed)


class FeedEvent(BaseModel):
    id: uuid.UUID  # delivery ID: the event as delivered to this org's watch
    event_id: uuid.UUID
    watch_id: uuid.UUID
    competitor_id: uuid.UUID
    competitor_name: str
    source_url: str
    event_type: ChangeType
    field_key: str
    old_value: dict[str, Any] | None
    new_value: dict[str, Any] | None
    confidence: float
    first_seen_at: datetime
    confirmed_at: datetime


class FeedEventDetail(FeedEvent):
    confirmations: int
    before: EvidenceSide
    after: EvidenceSide


class EventPage(BaseModel):
    items: list[FeedEvent]
    next_cursor: str | None
