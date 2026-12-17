"""Operator (platform staff) console contracts (spec Section 08 "Admin
cost console", Section 07 "Founder reporting"). Money is decimal USD
strings: costs are the resource ledger's estimates, revenue is what
customers paid (tax excluded). Ratios are 0..1; margin percentages are
0..100 and None without revenue."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class ConsoleTotals(BaseModel):
    runs: int
    failed_runs: int
    cost_usd: str
    allocated_usd: str  # charged to organizations
    unallocated_usd: str  # retry overhead, rounding, runs that served nobody
    render_ratio: float  # checks that needed a browser render / all checks
    retry_rate: float  # runs needing more than one HTTP request / all runs
    shared_savings_usd: str  # cost avoided because one fetch served several orgs
    deliveries: int
    render_cost_usd: str  # browser renders (included in cost_usd)
    revenue_usd: str  # paid invoices in the window, tax excluded (USD only)
    gross_margin_usd: str  # revenue - allocated cost
    gross_margin_pct: float | None
    non_usd_invoices: int  # paid invoices in other currencies, left out of revenue


class SourceCostRow(BaseModel):
    source_id: uuid.UUID
    canonical_url: str
    host: str
    policy_status: str
    policy_reason: str | None
    health_status: str
    last_success_at: datetime | None
    active_watches: int
    orgs_served: int
    runs: int
    failed_runs: int
    render_ratio: float
    retry_rate: float
    cost_usd: str
    shared_savings_usd: str
    render_cost_usd: str


class OrgCostRow(BaseModel):
    org_id: uuid.UUID
    org_name: str
    plan_code: str | None
    allocated_usd: str
    render_cost_usd: str
    runs_served: int
    checks_committed: int
    revenue_usd: str
    gross_margin_usd: str
    gross_margin_pct: float | None
    monthly_price_usd: str | None  # plan plus add-ons
    cycle_cost_usd: str  # allocated since the current cycle started
    cycle_cost_share: float | None  # cycle cost / monthly price
    cost_alert: bool


class PlanCostRow(BaseModel):
    plan_code: str
    plan_name: str
    orgs: int
    allocated_usd: str
    render_cost_usd: str
    revenue_usd: str
    gross_margin_usd: str
    gross_margin_pct: float | None


class CostAlertRow(BaseModel):
    org_id: uuid.UUID
    org_name: str
    plan_code: str
    cycle_cost_usd: str
    monthly_price_usd: str
    share: float  # of the monthly price
    threshold_pct: int


class QueueHealth(BaseModel):
    due_now: int  # schedulable watches on approved sources that are due
    overdue: int  # due for longer than the grace window
    oldest_overdue_seconds: int | None
    grace_seconds: int
    reservations_open: int
    stuck_reservations: int  # older than COMI_STUCK_RESERVATION_MINUTES
    oldest_reservation_seconds: int | None
    leased_runs: int
    outbox_pending: int
    oldest_outbox_seconds: int | None


class AdminConsoleOut(BaseModel):
    generated_at: datetime
    window_days: int
    totals: ConsoleTotals
    sources: list[SourceCostRow]
    orgs: list[OrgCostRow]
    plans: list[PlanCostRow]
    cost_alerts: list[CostAlertRow]
    cost_alert_share_pct: int
    queue: QueueHealth


class SourcePauseIn(BaseModel):
    """Pause or resume: the reason is recorded in the audit log."""

    reason: str = Field(min_length=3, max_length=500)


class SourceStateOut(BaseModel):
    source_id: uuid.UUID
    policy_status: str
    policy_reason: str | None
