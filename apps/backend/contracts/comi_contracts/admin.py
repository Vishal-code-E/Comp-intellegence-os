"""Operator (platform staff) console contracts (spec Section 08 "Admin
cost console"). Money is decimal USD strings from the resource ledger's
estimated costs; ratios are 0..1."""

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


class OrgCostRow(BaseModel):
    org_id: uuid.UUID
    org_name: str
    allocated_usd: str
    runs_served: int
    checks_committed: int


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
    queue: QueueHealth


class SourcePauseIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class SourceStateOut(BaseModel):
    source_id: uuid.UUID
    policy_status: str
    policy_reason: str | None
