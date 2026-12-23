"""Billing provider seam (spec Section 06 "Billing lifecycle").

Routes talk to a ``BillingGateway``; the Stripe implementation lives in
``comi_worker.stripe_billing``. With no
``COMI_STRIPE_SECRET_KEY`` the gateway is ``NotConfigured`` and every
billing action answers 503 ``billing_not_configured``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from functools import lru_cache
from typing import Protocol

from sqlalchemy.orm import Session

from comi_core.models import Addon, BillingEvent, Plan, Subscription
from comi_core.settings import get_settings
from comi_api.errors import ApiError


class BillingGateway(Protocol):
    name: str | None
    live: bool  # real money; False in the provider's test mode
    tax_added: bool  # the provider adds sales tax or VAT to our prices

    def start_checkout(self, session: Session, org_id: uuid.UUID, user_id: uuid.UUID | None, plan: Plan,
                       addons: list[tuple[Addon, int]], customer_id: str | None) -> str:
        """Provider-hosted checkout for a new subscription; returns its URL."""
        ...

    def confirm_checkout(self, session: Session, org_id: uuid.UUID, now: datetime) -> str:
        """Settle the organization's latest checkout with the provider."""
        ...

    def close_checkouts(self, session: Session, org_id: uuid.UUID) -> None:
        """Make open checkouts unpayable; refuses (409) if one was just paid."""
        ...

    def portal_url(self, org_id: uuid.UUID, customer_id: str) -> str: ...

    def upgrade(self, session: Session, sub: Subscription, target: Plan, now: datetime,
                request_key: str) -> dict: ...

    def add_addons(self, session: Session, sub: Subscription, addons: list[tuple[Addon, int]], now: datetime,
                   request_key: str) -> dict: ...

    def schedule_downgrade(self, session: Session, sub: Subscription, target: Plan) -> None: ...

    def cancel_downgrade(self, session: Session, sub: Subscription) -> None: ...

    def verify_webhook(self, headers: dict[str, str], body: bytes) -> dict:
        """Verify signature and replay window; return the provider event."""
        ...

    def ingest(self, session: Session, event: dict, now: datetime) -> tuple[BillingEvent, bool]: ...


def _unavailable(*_args, **_kwargs):
    raise ApiError(503, "billing_not_configured",
                   "no payment provider is configured; checkout, add-ons and plan upgrades are unavailable")


class NotConfigured:
    name = None
    live = tax_added = False
    start_checkout = confirm_checkout = portal_url = upgrade = add_addons = schedule_downgrade = cancel_downgrade = \
        verify_webhook = ingest = staticmethod(_unavailable)

    def close_checkouts(self, session: Session, org_id: uuid.UUID) -> None:
        """Nothing was sold, so nothing is open."""


@lru_cache
def _configured() -> BillingGateway:
    from comi_worker.stripe_billing import build_gateway

    return build_gateway(get_settings()) or NotConfigured()  # type: ignore[return-value]


def get_billing() -> BillingGateway:
    """FastAPI dependency (overridden in tests)."""
    return _configured()
