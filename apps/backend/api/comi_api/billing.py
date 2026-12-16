"""Billing provider interface (DEV-05 will implement it).

The API never talks to a payment provider directly. A provider adapter
implements ``BillingGateway``: hosted checkout for upgrades and add-ons,
and signature-verified, idempotent webhooks that translate provider price
IDs (``provider_prices``) into plan/add-on versions and then call
``comi_worker.lifecycle.apply_now`` / ``comi_worker.plans.grant_addon``.
Until then ``NotConfigured`` answers 503 ``billing_not_configured``.
"""

from __future__ import annotations

import uuid
from typing import Protocol

from comi_core.models import Plan
from comi_api.errors import ApiError


class BillingGateway(Protocol):
    name: str | None

    def checkout_url(self, org_id: uuid.UUID, plan: Plan | None, addons: dict[str, int]) -> str:
        """Provider-hosted checkout for an upgrade and/or add-ons."""
        ...

    def verify_webhook(self, headers: dict[str, str], body: bytes) -> dict:
        """Verify signature and replay window; return the provider event."""
        ...


class NotConfigured:
    name = None

    def checkout_url(self, org_id: uuid.UUID, plan: Plan | None, addons: dict[str, int]) -> str:
        raise ApiError(503, "billing_not_configured",
                       "no payment provider is configured; upgrades and add-ons are unavailable")

    def verify_webhook(self, headers: dict[str, str], body: bytes) -> dict:
        raise ApiError(503, "billing_not_configured", "no payment provider is configured")


_gateway: BillingGateway = NotConfigured()


def get_billing() -> BillingGateway:
    """FastAPI dependency (override in tests or when a provider is added)."""
    return _gateway
