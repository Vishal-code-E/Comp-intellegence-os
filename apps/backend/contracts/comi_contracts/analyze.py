"""Paste-and-analyze: one input (pricing link, competitor name, or pasted
pricing text/HTML) in, plans and plain-language highlights out. Nothing is
stored; tracking the result uses the competitor and watch endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

InputKind = Literal["url", "name", "html", "text", "invalid"]
AnalysisStatus = Literal["complete", "partial", "empty", "blocked", "not_found", "invalid", "choose"]


class AnalyzeIn(BaseModel):
    input: str = Field(min_length=1, max_length=200_000)


class AnalyzedPlan(BaseModel):
    name: str
    price: str = Field(description="Display label, e.g. '$12 per user / month', 'Free', 'Contact sales'")
    amount_minor: int | None
    currency: str | None
    billing_period: str
    pricing_unit: str
    kind: str = Field(description="amount | free | contact_sales")
    trial_days: int | None
    confidence: float


class AnalysisOut(BaseModel):
    input_kind: InputKind
    status: AnalysisStatus
    message: str
    source_url: str | None = Field(description="The page the plans came from; null for pasted input")
    can_track: bool = Field(description="True when the plans came from a public page that can be watched")
    competitor_name: str | None = Field(description="The typed name, or one derived from the page's host")
    website: str | None = Field(description="Origin of source_url, for matching or creating a competitor")
    candidates: list[str] = Field(description="status 'choose': websites that match a typed name")
    plans: list[AnalyzedPlan]
    highlights: list[str]
    warnings: list[str]
    tried_urls: list[str]
