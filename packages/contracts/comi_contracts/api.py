from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

PolicyStatus = Literal["pending", "approved", "disallowed", "blocked", "unsupported"]
HealthStatus = Literal["unknown", "healthy", "degraded", "failing", "stopped"]


class SourceCreate(BaseModel):
    url: str = Field(max_length=2048)
    locale: str = Field(default="", max_length=20)
    region: str = Field(default="", max_length=20)


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    canonical_url: str
    host: str
    locale: str
    region: str
    render_profile: str
    policy_status: PolicyStatus
    policy_reason: str | None
    health_status: HealthStatus
    consecutive_failures: int
    last_success_at: datetime | None
    baseline_observation_id: uuid.UUID | None
    latest_observation_id: uuid.UUID | None


class FieldOut(BaseModel):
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


class ObservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    fetch_run_id: uuid.UUID
    captured_at: datetime
    status: str
    parser_version: str
    normalized_hash: str
    field_count: int
    evidence_ref: str | None
    fields: list[FieldOut] = []


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    event_type: str
    field_key: str
    old_value: dict[str, Any] | None
    new_value: dict[str, Any] | None
    confidence: float
    confirmation_state: str
    confirmations: int
    old_observation_id: uuid.UUID
    new_observation_id: uuid.UUID
    first_seen_at: datetime
    confirmed_at: datetime | None


class CheckOut(BaseModel):
    run_id: uuid.UUID
    status: str
    duplicate: bool
    observation_id: uuid.UUID | None
    baseline_set: bool
    events_created: list[uuid.UUID]
    events_confirmed: list[uuid.UUID]
    note: str | None


class CostRow(BaseModel):
    source_id: uuid.UUID
    canonical_url: str
    runs: int
    http_requests: int
    bytes: int
    duration_ms_p50: float | None
    duration_ms_p95: float | None
    estimated_cost_usd: str


class ErrorOut(BaseModel):
    code: str
    message: str
    request_id: str | None = None


# ------------------------------------------------- one-box analysis


class AnalyzeIn(BaseModel):
    input: str = Field(min_length=1, max_length=200_000,
                       description="A pricing page URL or domain, a competitor name, or pasted page HTML/text.")


class PlanOut(BaseModel):
    name: str
    price: str
    amount_minor: int | None
    currency: str | None
    billing_period: str
    pricing_unit: str
    kind: Literal["amount", "free", "contact_sales"]
    trial_days: int | None
    confidence: float


class AnalysisOut(BaseModel):
    input_kind: Literal["url", "name", "html", "text", "invalid"]
    status: Literal["complete", "partial", "empty", "blocked", "not_found", "invalid"]
    message: str
    source_url: str | None
    can_track: bool
    plans: list[PlanOut]
    highlights: list[str]
    warnings: list[str]
    tried_urls: list[str]


class TrackIn(BaseModel):
    url: str = Field(max_length=2048)


class TrackOut(BaseModel):
    source: SourceOut
    tracking: bool
    message: str
    check: CheckOut | None = None
