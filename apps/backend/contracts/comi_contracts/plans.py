"""Step 2 contracts: plan catalog, subscription, usage, usage preview and
plan changes (spec Sections 06 and 07). Money is integer minor units
(US cents). Limit conflicts are 409 ``ErrorOut`` with ``details`` holding
``metric``, ``limit``, ``current`` and ``requested``."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from comi_contracts.tenant import InvitableRole, MAX_INTERVAL_S, MIN_INTERVAL_S


class PlanDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    version: int
    name: str
    price_minor: int
    currency: str
    seats: int
    competitors: int
    active_pages: int
    checks_per_cycle: int
    min_interval_seconds: int
    browser_seconds_per_cycle: int
    history_days: int
    weekly_digest: bool
    csv_export: bool
    white_label: bool


class AddonDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    version: int
    name: str
    metric: str  # page slots add active_pages only, never checks
    units: int
    price_minor: int
    currency: str


class Catalog(BaseModel):
    plans: list[PlanDetail]
    addons: list[AddonDetail]


class Limits(BaseModel):
    """Effective limits: plan plus add-ons. None = no allowance."""
    seats: int | None
    competitors: int | None
    active_pages: int | None
    checks_per_cycle: int | None
    min_interval_seconds: int | None
    browser_seconds_per_cycle: int | None


class CycleOut(BaseModel):
    key: str
    start: datetime
    end: datetime
    days: float


class AddonHolding(BaseModel):
    entitlement_id: uuid.UUID
    code: str
    name: str
    metric: str
    quantity: int
    total_units: int
    price_minor_each: int
    effective_from: datetime
    effective_to: datetime | None


class PlanRef(BaseModel):
    code: str
    version: int
    name: str


class WatchSlowdown(BaseModel):
    watch_id: uuid.UUID
    from_seconds: int
    to_seconds: int


class DowngradeOutcomeOut(BaseModel):
    selection_used: bool
    keep_watch_ids: list[uuid.UUID]
    pause_watch_ids: list[uuid.UUID]
    slow_watches: list[WatchSlowdown]
    keep_member_ids: list[uuid.UUID]
    suspend_member_ids: list[uuid.UUID]
    revoke_invite_ids: list[uuid.UUID]
    projected_checks: int


class PlanChangeOut(BaseModel):
    id: uuid.UUID
    status: Literal["scheduled", "applied", "canceled"]
    from_plan: PlanRef
    to_plan: PlanRef
    effective_at: datetime
    keep_watch_ids: list[uuid.UUID] | None
    keep_member_ids: list[uuid.UUID] | None
    # Scheduled: what would happen if applied now. Applied: what happened.
    outcome: DowngradeOutcomeOut
    rule: list[str] | None  # the deterministic rule, when no selection was given
    created_at: datetime
    applied_at: datetime | None


BillingStateName = Literal["ok", "grace", "paused"]


class BillingInfo(BaseModel):
    provider: str | None  # None when no payment provider is configured
    checkout_available: bool
    test_mode: bool = False  # the provider takes test cards only; no real money moves
    tax_added: bool = False  # sales tax or VAT is added to prices at checkout
    # A live provider subscription exists: upgrades and add-ons change it in
    # place (prorated); otherwise they start a hosted checkout.
    has_provider_subscription: bool = False
    portal_available: bool = False  # Owner can open the provider's billing portal
    # ok; grace: a payment failed, checks continue until payment_grace_until;
    # paused: new checks are paused (reads, data and members are kept).
    state: BillingStateName = "ok"
    state_reason: str | None = None  # payment_failed, payment_overdue, subscription_canceled, ...
    state_message: str | None = None
    payment_failed_at: datetime | None = None
    payment_grace_until: datetime | None = None
    cancel_at_period_end: bool = False
    # A trial without a subscription: when new checks pause (or paused).
    trial_ends_at: datetime | None = None


class SubscriptionOut(BaseModel):
    plan: PlanDetail
    status: str
    cycle: CycleOut
    next_reset: datetime
    grace_until: datetime | None
    addons: list[AddonHolding]
    effective_limits: Limits
    pending_change: PlanChangeOut | None
    billing: BillingInfo


class Meter(BaseModel):
    limit: int | None
    used: int
    remaining: int | None


class SeatMeter(Meter):
    members: int
    pending_invites: int


class ChecksMeter(BaseModel):
    limit: int | None
    committed: int
    reserved: int
    used: int  # committed + reserved
    remaining: int | None
    percent_used: float | None
    projected_cycle_checks: int  # steady state per cycle at current schedules
    projected_cycle_total: int  # used + still scheduled this cycle
    projected_exhaustion_at: datetime | None  # None = lasts until next_reset
    alerts_sent: list[int]  # thresholds (percent) already alerted this cycle


class UsageOut(BaseModel):
    cycle: CycleOut
    next_reset: datetime
    subscription_status: str | None
    quota_exhausted: bool
    seats: SeatMeter
    active_pages: Meter
    competitors: Meter
    checks: ChecksMeter
    browser_seconds: Meter


class ProposedWatch(BaseModel):
    interval_seconds: int = Field(ge=MIN_INTERVAL_S, le=MAX_INTERVAL_S)
    count: int = Field(default=1, ge=1, le=1000)


class WatchScheduleChange(BaseModel):
    watch_id: uuid.UUID
    interval_seconds: int | None = Field(default=None, ge=MIN_INTERVAL_S, le=MAX_INTERVAL_S)
    status: Literal["active", "paused"] | None = None


class UsagePreviewIn(BaseModel):
    add: list[ProposedWatch] = Field(default_factory=list, max_length=50)
    changes: list[WatchScheduleChange] = Field(default_factory=list, max_length=500)


class ProjectionOut(BaseModel):
    active_pages: int
    current_cycle_checks: int
    next_cycle_checks: int
    projected_checks: int  # the larger of the two: what must fit the allowance
    remaining_cycle_checks: int
    projected_exhaustion_at: datetime | None


class PageCheck(BaseModel):
    limit: int | None
    current: int
    requested: int
    fits: bool


class IntervalViolation(BaseModel):
    watch_id: uuid.UUID | None = None
    add_index: int | None = None
    requested: int
    minimum: int


class ShortfallOptions(BaseModel):
    reduce_checks_by: int
    addon_code: str
    addon_packs_needed: int
    addon_price_minor: int | None
    max_new_watches_at_interval: int | None  # when all proposed watches share one interval
    min_interval_to_fit: int | None  # whole hours, for the proposed watches


class UsagePreviewOut(BaseModel):
    cycle: CycleOut
    next_cycle: CycleOut
    allowance: int | None
    current: ProjectionOut
    proposed: ProjectionOut
    shortfall: int
    fits: bool
    pages: PageCheck
    interval_violations: list[IntervalViolation]
    options: ShortfallOptions | None


class PlanChangeIn(BaseModel):
    plan_code: str = Field(min_length=1, max_length=40)
    plan_version: int | None = None  # default: latest version
    # Optional selection of what stays active after a downgrade; omitted
    # lists are decided by the disclosed deterministic rule.
    keep_watch_ids: list[uuid.UUID] | None = Field(default=None, max_length=1000)
    keep_member_ids: list[uuid.UUID] | None = Field(default=None, max_length=1000)


class PlanChangePreviewOut(BaseModel):
    kind: Literal["downgrade", "upgrade"]
    from_plan: PlanRef
    to_plan: PlanRef
    effective_at: datetime | None  # cycle end for downgrades; upgrades after payment
    limits: Limits
    outcome: DowngradeOutcomeOut | None
    rule: list[str]
    grace_days: int


class CheckoutOut(BaseModel):
    """redirect: open ``checkout_url`` (hosted checkout). action_required:
    the payment needs the customer; open ``checkout_url`` (hosted invoice).
    applied: paid and in effect now (prorated)."""

    status: Literal["redirect", "action_required", "applied"]
    checkout_url: str | None = None


class CheckoutIn(BaseModel):
    """Start a subscription through hosted checkout. ``plan_code`` defaults
    to the current plan; add-ons are code -> quantity."""

    plan_code: str | None = Field(default=None, max_length=40)
    plan_version: int | None = Field(default=None, ge=1)
    addons: dict[str, int] = Field(default_factory=dict, max_length=10)


class AddonPurchaseIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    quantity: int = Field(default=1, ge=1, le=50)


class CheckoutStatusOut(BaseModel):
    """The workspace's latest checkout, confirmed with the provider. none: no
    checkout was started; open: not paid; processing: paid, the subscription
    is not active yet; complete: the subscription is active; expired."""

    status: Literal["none", "open", "processing", "complete", "expired"]


class PortalOut(BaseModel):
    url: str


class WebhookAck(BaseModel):
    received: bool
    status: Literal["processed", "ignored"]
    outcome: str | None
    duplicate: bool


class MemberUpdate(BaseModel):
    # active re-checks the seat limit; suspended frees the seat (the member
    # keeps nothing but is never deleted).
    status: Literal["active", "suspended"] | None = None
    role: InvitableRole | None = None
