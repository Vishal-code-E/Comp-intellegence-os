"""Account lifecycle and in-app notifications: password reset and change,
personal data export, account and workspace deletion, the notification bell."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field


class PasswordForgotIn(BaseModel):
    email: EmailStr


class PasswordResetIn(BaseModel):
    token: str = Field(min_length=1, max_length=2000)
    password: str = Field(min_length=12, max_length=256)


class PasswordChangeIn(BaseModel):
    # Required when the account already has a password; SSO-only accounts may set one.
    current_password: str | None = Field(default=None, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class AccountDeleteIn(BaseModel):
    # The account's email address, typed to confirm.
    confirm_email: EmailStr
    # Required when the account has a password.
    password: str | None = Field(default=None, max_length=256)


class WorkspaceDeleteIn(BaseModel):
    # The workspace name, typed to confirm.
    confirm_name: str = Field(min_length=1, max_length=200)


class AccountExport(BaseModel):
    """Everything stored about the caller as a person (GDPR access request)."""

    exported_at: datetime
    profile: dict[str, Any]
    sign_in_methods: list[dict[str, Any]]
    memberships: list[dict[str, Any]]
    # Sent to the account's (verified) address.
    invitations: list[dict[str, Any]]
    sessions: list[dict[str, Any]]
    saved_changes: list[dict[str, Any]]
    notifications: list[dict[str, Any]]
    support_messages: list[dict[str, Any]]
    # The person's own actions, newest first; at most 10,000 of the total.
    audit_events: list[dict[str, Any]]
    audit_events_total: int


NotificationKind = Literal["change", "usage", "billing"]


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    body: str | None
    link: str | None
    created_at: datetime
    read: bool


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread: int


class NotificationsRead(BaseModel):
    # Mark these as read; omit to mark everything in the workspace as read.
    ids: list[uuid.UUID] | None = Field(default=None, max_length=200)


class OwnershipTransferIn(BaseModel):
    # An active member who becomes an owner; the caller becomes an admin.
    user_id: uuid.UUID
