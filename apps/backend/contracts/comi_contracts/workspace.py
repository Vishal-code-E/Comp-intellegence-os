"""Workspace contracts for the Compeior web app: feed summary, saved
changes, the organization audit log, workspace and profile settings, and the
public contact form."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field

from comi_contracts.tenant import ChangeType, FeedEvent


# ------------------------------------------------------------ feed summary


class TypeCount(BaseModel):
    event_type: ChangeType
    count: int


class CompetitorCount(BaseModel):
    competitor_id: uuid.UUID
    competitor_name: str
    count: int


class DayCount(BaseModel):
    date: date  # UTC calendar day
    count: int


class EventSummary(BaseModel):
    """Confirmed changes delivered to this organization's watches in a window
    of whole UTC days ending today."""

    since: datetime
    until: datetime
    days: int
    total: int
    previous_total: int  # same-length window immediately before ``since``
    by_type: list[TypeCount]
    by_competitor: list[CompetitorCount]
    daily: list[DayCount]


# ----------------------------------------------------------- saved changes


class SavedEvent(FeedEvent):
    saved_at: datetime


class SavedIds(BaseModel):
    ids: list[uuid.UUID]  # feed item (delivery) IDs the caller saved


# --------------------------------------------------------------- audit log


class AuditEntry(BaseModel):
    id: uuid.UUID
    action: str
    actor_user_id: uuid.UUID | None
    actor_email: str | None
    actor_name: str | None
    target: str | None
    details: dict[str, Any]
    created_at: datetime


class AuditPage(BaseModel):
    items: list[AuditEntry]
    next_cursor: str | None


# ---------------------------------------------------------------- settings


class OrgUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)


# ----------------------------------------------------------- notifications


class NotificationPrefsUpdate(BaseModel):
    weekly_brief: bool


class NotificationPrefs(BaseModel):
    """The caller's own email choices in this workspace."""

    weekly_brief: bool
    # False until the server has an email sender: the choice is kept, but
    # nothing is sent.
    delivery_available: bool
    next_brief_at: datetime


# ----------------------------------------------------------------- contact

ContactTopic = Literal["product", "sales", "billing", "support", "other"]


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    topic: ContactTopic = "product"
    message: str = Field(min_length=10, max_length=5000)


class ContactAccepted(BaseModel):
    # The message is stored and then emailed to the team, which can take a
    # while (or need email to be connected), so this never claims it was sent.
    status: Literal["received"] = "received"
    reference: uuid.UUID
