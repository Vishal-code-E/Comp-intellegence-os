"""Stripe adapter for the billing domain in ``billing.py``.

* Card details are entered on Stripe-hosted pages (Checkout, Customer
  Portal, hosted invoice) and never reach this service.
* Webhooks are verified with Stripe's library (HMAC signature plus a replay
  window), stored once per event ID, then processed. Processing is driven
  by the event body, so a redelivery gives the same result. Only refunds
  and chargebacks need a lookup: they name a payment, not an invoice.
* One open Checkout per organization: starting another closes the first, so
  two tabs cannot both be paid.
* Test and live mode never mix: a live key needs everything in
  ``production.live_problems``, events of the other mode are ignored, and a
  database that holds billing records of the other mode is refused, so
  a plan "paid" with a test card is worth nothing in production.
* ``StripeApi`` is the only code that calls Stripe; tests replace it.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Protocol

import stripe
from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_core.models import (
    Addon, BillingCheckout, BillingDispute, BillingEvent, Organization, Plan, ProviderPrice, Subscription,
    User,
)
from comi_core.production import LIVE_KEY_PREFIXES, UnsafeProductionConfig, live_problems
from comi_core.settings import Settings
from comi_worker import billing, lifecycle
from comi_worker.billing import BillingError, DisputeSnapshot, InvoiceSnapshot, Item, PriceEntry, SubscriptionSnapshot

log = logging.getLogger(__name__)

PROVIDER = "stripe"
TEST_KEY_PREFIXES = ("sk_test_", "rk_test_")
SUBSCRIPTION_EVENTS = ("customer.subscription.created", "customer.subscription.updated",
                       "customer.subscription.deleted")
DISPUTE_EVENTS = ("charge.dispute.created", "charge.dispute.updated", "charge.dispute.closed")
# What the webhook endpoint must subscribe to (scripts/stripe_setup.py prints it).
HANDLED_EVENTS = ("checkout.session.completed", "checkout.session.expired", "invoice.paid", "invoice.payment_failed",
                  "invoice.voided", "charge.refunded", *DISPUTE_EVENTS, *SUBSCRIPTION_EVENTS)
# Stripe allows 30 minutes to 24 hours; the margin covers clock differences.
CHECKOUT_TTL = timedelta(minutes=35)


class StripeApi(Protocol):
    def create_checkout_session(self, params: dict, idempotency_key: str) -> dict: ...
    def retrieve_checkout_session(self, session_id: str) -> dict: ...
    def expire_checkout_session(self, session_id: str) -> dict: ...
    def invoice_for_payment(self, payment_intent: str) -> str | None: ...
    def create_portal_session(self, params: dict) -> dict: ...
    def retrieve_subscription(self, subscription_id: str) -> dict: ...
    def update_subscription(self, subscription_id: str, params: dict, idempotency_key: str) -> dict: ...
    def create_schedule(self, subscription_id: str) -> dict: ...
    def retrieve_schedule(self, schedule_id: str) -> dict: ...
    def update_schedule(self, schedule_id: str, params: dict) -> dict: ...
    def release_schedule(self, schedule_id: str) -> dict: ...


def _provider_errors(fn):
    """Stripe SDK errors become a ``BillingError`` that says what the caller can
    do. Neither it nor the log line includes request parameters; the log has
    Stripe's request ID, which finds the call in its dashboard."""
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except stripe.StripeError as exc:
            log.warning("stripe call %s failed: %s code=%s request=%s", fn.__name__, type(exc).__name__,
                        exc.code, exc.request_id)
            if isinstance(exc, stripe.CardError):
                raise BillingError("card_declined", "the card was declined; nothing was changed", 402) from exc
            if isinstance(exc, stripe.IdempotencyError):
                raise BillingError("change_already_submitted", "this change was already sent to the payment provider",
                                   409) from exc
            if isinstance(exc, (stripe.RateLimitError, stripe.APIConnectionError)):
                raise BillingError("billing_provider_unavailable",
                                   "the payment provider can't be reached right now; try again shortly", 503) from exc
            if exc.code == "resource_missing":
                raise BillingError("provider_object_missing", "the payment provider doesn't know this object",
                                   502) from exc
            raise BillingError("billing_provider_error", "the payment provider could not complete the request",
                               502, {"provider_error": type(exc).__name__}) from exc
    wrapped.__name__ = fn.__name__
    return wrapped


class SdkStripeApi:
    """Calls Stripe through the official SDK; returns plain dicts."""

    def __init__(self, secret_key: str) -> None:
        self._v1 = stripe.StripeClient(secret_key, max_network_retries=2).v1

    @_provider_errors
    def create_checkout_session(self, params: dict, idempotency_key: str) -> dict:
        return self._v1.checkout.sessions.create(params, {"idempotency_key": idempotency_key}).to_dict()

    @_provider_errors
    def retrieve_checkout_session(self, session_id: str) -> dict:
        return self._v1.checkout.sessions.retrieve(session_id).to_dict()

    @_provider_errors
    def expire_checkout_session(self, session_id: str) -> dict:
        return self._v1.checkout.sessions.expire(session_id).to_dict()

    @_provider_errors
    def invoice_for_payment(self, payment_intent: str) -> str | None:
        found = self._v1.invoice_payments.list(
            {"payment": {"type": "payment_intent", "payment_intent": payment_intent}, "limit": 1}).to_dict()["data"]
        return _id(found[0].get("invoice")) if found else None

    @_provider_errors
    def create_portal_session(self, params: dict) -> dict:
        return self._v1.billing_portal.sessions.create(params).to_dict()

    @_provider_errors
    def retrieve_subscription(self, subscription_id: str) -> dict:
        return self._v1.subscriptions.retrieve(subscription_id, {"expand": ["latest_invoice"]}).to_dict()

    @_provider_errors
    def update_subscription(self, subscription_id: str, params: dict, idempotency_key: str) -> dict:
        return self._v1.subscriptions.update(subscription_id, params,
                                             {"idempotency_key": idempotency_key}).to_dict()

    @_provider_errors
    def create_schedule(self, subscription_id: str) -> dict:
        return self._v1.subscription_schedules.create({"from_subscription": subscription_id}).to_dict()

    @_provider_errors
    def retrieve_schedule(self, schedule_id: str) -> dict:
        return self._v1.subscription_schedules.retrieve(schedule_id).to_dict()

    @_provider_errors
    def update_schedule(self, schedule_id: str, params: dict) -> dict:
        return self._v1.subscription_schedules.update(schedule_id, params).to_dict()

    @_provider_errors
    def release_schedule(self, schedule_id: str) -> dict:
        return self._v1.subscription_schedules.release(schedule_id).to_dict()


# ---------------------------------------------------------------- parsing


def _ts(value: Any) -> datetime | None:
    return datetime.fromtimestamp(int(value), tz=timezone.utc) if value else None


def _id(value: Any) -> str | None:
    """An expandable field: either an ID string or an object with an id."""
    if isinstance(value, dict):
        return value.get("id")
    return value or None


def _org(metadata: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str((metadata or {}).get("org_id")))
    except (ValueError, TypeError):
        return None


def subscription_snapshot(obj: dict) -> SubscriptionSnapshot:
    items = [Item(item_id=i["id"], price_id=_id(i.get("price")) or "", quantity=int(i.get("quantity") or 0))
             for i in (obj.get("items") or {}).get("data", [])]
    raw_items = (obj.get("items") or {}).get("data", [])
    # Newer API versions keep the billing period on the items.
    start = obj.get("current_period_start") or (raw_items[0].get("current_period_start") if raw_items else None)
    end = obj.get("current_period_end") or (raw_items[0].get("current_period_end") if raw_items else None)
    return SubscriptionSnapshot(
        provider=PROVIDER, subscription_id=obj["id"], customer_id=_id(obj.get("customer")), status=obj["status"],
        items=items, period_start=_ts(start), period_end=_ts(end),
        cancel_at_period_end=bool(obj.get("cancel_at_period_end")), canceled_at=_ts(obj.get("canceled_at")),
        schedule_id=_id(obj.get("schedule")), org_hint=_org(obj.get("metadata")),
    )


def invoice_snapshot(obj: dict, status: Literal["paid", "failed", "void"]) -> InvoiceSnapshot:
    details = ((obj.get("parent") or {}).get("subscription_details")
               or obj.get("subscription_details") or {})
    sub_id = _id(details.get("subscription")) or _id(obj.get("subscription"))
    total, excl = obj.get("total"), obj.get("total_excluding_tax")
    tax = (int(total) - int(excl)) if total is not None and excl is not None else int(obj.get("tax") or 0)
    return InvoiceSnapshot(
        provider=PROVIDER, invoice_id=obj["id"], subscription_id=sub_id, customer_id=_id(obj.get("customer")),
        status=status, currency=str(obj.get("currency") or "usd"), amount_due_minor=int(obj.get("amount_due") or 0),
        amount_paid_minor=int(obj.get("amount_paid") or 0), tax_minor=max(0, tax),
        billing_reason=obj.get("billing_reason"), period_start=_ts(obj.get("period_start")),
        period_end=_ts(obj.get("period_end")), created_at=_ts(obj.get("created")) or datetime.now(timezone.utc),
        org_hint=_org(details.get("metadata")) or _org(obj.get("metadata")),
    )


def _dispute_invoice(session: Session, dispute_id: str) -> str | None:
    return session.execute(select(BillingDispute.provider_invoice_id).where(
        BillingDispute.provider == PROVIDER, BillingDispute.provider_dispute_id == dispute_id)).scalar_one_or_none()


def _payment_event(session: Session, kind: str, obj: dict, as_of: datetime, api: StripeApi | None) -> str:
    """Refunds and chargebacks. They name a payment; Stripe is asked which
    invoice it paid. Payments that are not for an invoice are not ours."""
    invoice_id = _dispute_invoice(session, obj["id"]) if kind in DISPUTE_EVENTS else None
    if invoice_id is None:
        payment = _id(obj.get("payment_intent"))
        if payment is None:
            return "not_an_invoice_payment"
        if api is None:
            raise BillingError("provider_lookup_needed", "the payment's invoice must be looked up", 503)
        invoice_id = api.invoice_for_payment(payment)
        if invoice_id is None:
            return "not_an_invoice_payment"
    if kind == "charge.refunded":
        return billing.record_refund(session, PROVIDER, invoice_id, int(obj.get("amount_refunded") or 0), as_of)
    return billing.record_dispute(session, DisputeSnapshot(
        provider=PROVIDER, dispute_id=obj["id"], invoice_id=invoice_id, amount_minor=int(obj.get("amount") or 0),
        currency=str(obj.get("currency") or "usd"), reason=obj.get("reason"), status=str(obj.get("status") or ""),
        opened_at=_ts(obj.get("created")) or as_of), as_of)


APPLIED_OUTCOMES = ("synced", "completed", "expired", "paid", "failed", "void", "open", "refunded", "disputed")


def handle_event(session: Session, event: dict, now: datetime, api: StripeApi | None = None,
                 live: bool = False) -> tuple[str, str]:
    """Apply a verified event. Returns (status, outcome) for the event row."""
    if bool(event.get("livemode")) is not live:
        return "ignored", "wrong_mode_event"
    kind = event.get("type", "")
    obj = (event.get("data") or {}).get("object") or {}
    as_of = _ts(event.get("created")) or now
    if kind == "checkout.session.completed":
        if obj.get("mode") != "subscription":
            return "ignored", "not_a_subscription_checkout"
        if obj.get("payment_status") == "unpaid":
            return "ignored", "not_paid"
        outcome = billing.complete_checkout(session, PROVIDER, obj["id"], _id(obj.get("subscription")),
                                            _id(obj.get("customer")), now)
    elif kind == "checkout.session.expired":
        outcome = billing.expire_checkout(session, PROVIDER, obj["id"])
    elif kind in SUBSCRIPTION_EVENTS:
        outcome = billing.sync_subscription(session, subscription_snapshot(obj), as_of, now)
    elif kind == "invoice.paid":
        outcome = billing.record_invoice(session, invoice_snapshot(obj, "paid"), as_of)
    elif kind == "invoice.payment_failed":
        outcome = billing.record_invoice(session, invoice_snapshot(obj, "failed"), as_of)
    elif kind == "invoice.voided":
        outcome = billing.record_invoice(session, invoice_snapshot(obj, "void"), as_of)
    elif kind == "charge.refunded" or kind in DISPUTE_EVENTS:
        outcome = _payment_event(session, kind, obj, as_of, api)
    else:
        return "ignored", "unhandled_type"
    return ("processed" if outcome in APPLIED_OUTCOMES else "ignored"), outcome


def webhook_secrets(raw: str) -> list[str]:
    return [s.strip() for s in raw.split(",") if s.strip()]


def verify(body: bytes, signature: str | None, secret: str, tolerance: int) -> dict:
    """Verify the Stripe-Signature header (HMAC and timestamp within
    ``tolerance`` seconds) with Stripe's library, then parse the body.
    ``secret`` may hold two secrets, comma separated, during a rotation."""
    if not signature:
        raise BillingError("invalid_signature", "missing Stripe-Signature header", 400)
    try:
        text, secrets = body.decode("utf-8"), webhook_secrets(secret)
        for i, candidate in enumerate(secrets):
            try:
                stripe.WebhookSignature.verify_header(text, signature, candidate, tolerance)
                break
            except stripe.SignatureVerificationError:
                if i == len(secrets) - 1:
                    raise
        event = json.loads(body)
    except (stripe.SignatureVerificationError, UnicodeDecodeError, ValueError) as exc:
        raise BillingError("invalid_signature", "webhook signature verification failed", 400) from exc
    if not isinstance(event, dict) or not event.get("id") or not event.get("type"):
        raise BillingError("invalid_event", "webhook body is not an event", 400)
    return event


def ingest(session: Session, event: dict, now: datetime, api: StripeApi | None = None,
           live: bool = False) -> tuple[BillingEvent, bool]:
    """Store and process one verified event at most once; returns the event
    row and whether it had already been handled. A failure leaves the event
    ``failed`` (retried by redelivery or ``retry_failed``)."""
    row = billing.store_event(session, PROVIDER, event["id"], event["type"], event, _ts(event.get("created")))
    if row.status in ("processed", "ignored"):
        session.commit()
        return row, True
    row.attempts += 1
    try:
        with session.begin_nested():
            status, outcome = handle_event(session, event, now, api, live)
    except BillingError as exc:
        row.status, row.outcome, row.error = "failed", exc.code, exc.message[:500]
    except Exception as exc:  # noqa: BLE001 - recorded and retried
        # Only the type: database error text can echo event fields.
        log.error("billing event %s failed: %s", event["id"], type(exc).__name__)
        row.status, row.outcome, row.error = "failed", "error", type(exc).__name__
    else:
        row.status, row.outcome, row.error, row.processed_at = status, outcome, None, now
        row.org_id = _event_org(session, event)
    session.commit()
    return row, False


def _event_org(session: Session, event: dict) -> uuid.UUID | None:
    obj = (event.get("data") or {}).get("object") or {}
    hint = _org(obj.get("metadata"))
    if hint is not None and session.get(Organization, hint) is not None:
        return hint
    sub_id = obj["id"] if event.get("type") in SUBSCRIPTION_EVENTS else _id(obj.get("subscription"))
    if not sub_id and event.get("type", "").startswith("invoice."):
        sub_id = invoice_snapshot(obj, "paid").subscription_id
    if sub_id:
        return session.execute(select(Subscription.org_id).where(
            Subscription.provider == PROVIDER, Subscription.provider_subscription_id == sub_id)).scalar()
    return None


def retry_failed(session: Session, now: datetime, api: StripeApi | None = None, max_attempts: int = 10,
                 limit: int = 100, live: bool = False) -> int:
    """Reprocess stored events that failed (e.g. a price mapped later)."""
    ids = session.execute(
        select(BillingEvent.id).where(BillingEvent.provider == PROVIDER, BillingEvent.status.in_(("received", "failed")),
                                      BillingEvent.attempts < max_attempts)
        .order_by(BillingEvent.event_created_at).limit(limit)
    ).scalars().all()
    done = 0
    for event_id in ids:
        row = session.get(BillingEvent, event_id)
        if row is not None and row.payload:
            done += ingest(session, row.payload, now, api, live)[0].status == "processed"
    return done


# ---------------------------------------------------------------- gateway


def mixes_modes(session: Session, live: bool) -> bool:
    """Whether the database holds billing records of the other Stripe mode.
    Checkout IDs carry theirs; applied events cover the rest."""
    other = "cs_test_" if live else "cs_live_"
    checkout = select(BillingCheckout.id).where(
        BillingCheckout.provider == PROVIDER, BillingCheckout.provider_session_id.startswith(other, autoescape=True))
    event = select(BillingEvent.id).where(
        BillingEvent.provider == PROVIDER, BillingEvent.status == "processed",
        BillingEvent.payload["livemode"].astext == ("false" if live else "true"))
    return any(session.execute(q.limit(1)).first() is not None for q in (checkout, event))


def checkout_rules(settings: Settings) -> dict[str, Any]:
    """Checkout parameters that don't depend on who buys what
    (scripts/stripe_setup.py tries them against the account)."""
    params: dict[str, Any] = {
        # Cards (and the wallets behind them) confirm at once; bank debits
        # can bounce days after the plan was switched on.
        "allowed_payment_method_types": ["card"],
        # The address and postcode checks need the full billing address.
        "billing_address_collection": "required",
        # Charge the price shown in the app, in its currency.
        "adaptive_pricing": {"enabled": False},
    }
    if settings.stripe_tax == "automatic":
        params["automatic_tax"] = {"enabled": True}
        params["tax_id_collection"] = {"enabled": True}
    if settings.stripe_require_terms:
        site = settings.app_base_url.rstrip("/")
        params["consent_collection"] = {"terms_of_service": "required"}
        params["custom_text"] = {"terms_of_service_acceptance": {"message": (
            f"I agree to the [Terms of Service]({site}/terms) and the [Refund Policy]({site}/refunds). "
            "The subscription renews every month until I cancel.")}}
    return params


class StripeGateway:
    """``BillingGateway`` implementation. Plan and add-on changes on a live
    subscription are made with immediate proration and
    ``pending_if_incomplete``: Stripe applies them only once paid; if the
    payment needs the customer (e.g. 3-D Secure) the hosted invoice URL is
    returned and nothing changes until it is paid."""

    name = PROVIDER

    def __init__(self, api: StripeApi, settings: Settings, entries: list[PriceEntry]) -> None:
        self.api, self.settings, self.entries = api, settings, entries
        self.live = settings.stripe_secret_key.startswith(LIVE_KEY_PREFIXES)
        self.tax_added = settings.stripe_tax == "automatic"
        self._mapped = False

    # -- configuration
    def ensure_prices(self, session: Session) -> None:
        if not self._mapped:
            if mixes_modes(session, self.live):
                log.error("billing is off: this database holds Stripe %s-mode records but the key is %s-mode; "
                          "use a separate database per mode", *(("test", "live") if self.live else ("live", "test")))
                raise BillingError("billing_mode_mismatch", "billing records of another payment mode exist", 503)
            billing.ensure_price_map(session, PROVIDER, self.entries)
            self._mapped = True

    def _plan_price(self, plan: Plan) -> str:
        return billing.price_for(self.entries, "plan", plan.code, plan.version)

    def _addon_price(self, addon: Addon) -> str:
        return billing.price_for(self.entries, "addon", addon.code, addon.version)

    def _url(self, org_id: uuid.UUID, outcome: str) -> str:
        return f"{self.settings.app_base_url.rstrip('/')}/orgs/{org_id}/billing?billing={outcome}"

    def _require_webhooks(self) -> None:
        """Nothing is sold while payments could not be applied."""
        if not webhook_secrets(self.settings.stripe_webhook_secret):
            raise BillingError("billing_not_configured", "the webhook signing secret is not configured", 503)

    # -- webhooks
    def verify_webhook(self, headers: dict[str, str], body: bytes) -> dict:
        self._require_webhooks()
        return verify(body, headers.get("stripe-signature"), self.settings.stripe_webhook_secret,
                      self.settings.stripe_webhook_tolerance_seconds)

    def ingest(self, session: Session, event: dict, now: datetime) -> tuple[BillingEvent, bool]:
        self.ensure_prices(session)
        return ingest(session, event, now, self.api, self.live)

    # -- hosted pages
    def start_checkout(self, session: Session, org_id: uuid.UUID, user_id: uuid.UUID | None, plan: Plan,
                       addons: list[tuple[Addon, int]], customer_id: str | None) -> str:
        """Hosted Checkout for a new subscription (plan plus add-ons). The
        caller holds the organization's row lock."""
        self._require_webhooks()
        self.ensure_prices(session)
        self._close_open_checkouts(session, org_id)
        line_items = [{"price": self._plan_price(plan), "quantity": 1}]
        line_items += [{"price": self._addon_price(a), "quantity": q} for a, q in addons]
        co = BillingCheckout(org_id=org_id, provider=PROVIDER, plan_id=plan.id, requested_by=user_id,
                             addons={a.code: q for a, q in addons})
        session.add(co)
        session.flush()
        params: dict[str, Any] = {
            "mode": "subscription", "line_items": line_items, "client_reference_id": str(org_id),
            "metadata": {"org_id": str(org_id), "checkout_id": str(co.id)},
            "subscription_data": {"metadata": {"org_id": str(org_id)}},
            "success_url": self._url(org_id, "success"), "cancel_url": self._url(org_id, "canceled"),
            "expires_at": int((datetime.now(timezone.utc) + CHECKOUT_TTL).timestamp()),
            **checkout_rules(self.settings),
        }
        user = session.get(User, user_id) if user_id else None
        if customer_id:
            params["customer"] = customer_id
            params["customer_update"] = {"address": "auto", "name": "auto"}
        elif user is not None and user.email_verified_at is not None:
            params["customer_email"] = user.email
        result = self.api.create_checkout_session(params, idempotency_key=f"checkout:{co.id}")
        co.provider_session_id = result["id"]
        session.flush()
        return result["url"]

    def checkout_session(self, session_id: str) -> dict:
        """A session this Stripe account doesn't have (the key was changed to
        another account) can never be paid here, so it counts as expired."""
        try:
            return self.api.retrieve_checkout_session(session_id)
        except BillingError as exc:
            if exc.code == "provider_object_missing":
                return {"id": session_id, "status": "expired"}
            raise

    def _close_open_checkouts(self, session: Session, org_id: uuid.UUID) -> None:
        """Close earlier Checkout pages so only the new one can be paid. If one
        was just paid, apply it and refuse to sell a second subscription."""
        rows = session.execute(select(BillingCheckout).where(
            BillingCheckout.org_id == org_id, BillingCheckout.provider == PROVIDER, BillingCheckout.status == "open",
            BillingCheckout.provider_session_id.is_not(None))).scalars().all()
        for co in rows:
            remote = self.checkout_session(co.provider_session_id)  # type: ignore[arg-type]
            if remote.get("status") == "open":
                try:
                    remote = self.api.expire_checkout_session(co.provider_session_id)  # type: ignore[arg-type]
                except BillingError:  # paid or expired in the meantime
                    remote = self.checkout_session(co.provider_session_id)  # type: ignore[arg-type]
                    if remote.get("status") == "open":
                        raise
            if self._settle(session, co, remote, datetime.now(timezone.utc)) in ("complete", "processing"):
                session.commit()  # keep what was applied; the request itself is refused
                raise BillingError("checkout_already_paid",
                                   "a checkout for this workspace was just paid; you won't be charged again", 409)

    def close_checkouts(self, session: Session, org_id: uuid.UUID) -> None:
        """For a workspace that is being deleted. The caller holds its row lock."""
        if session.execute(select(BillingCheckout.id).where(
                BillingCheckout.org_id == org_id, BillingCheckout.provider == PROVIDER,
                BillingCheckout.status == "open").limit(1)).first() is not None:
            self.ensure_prices(session)
            self._close_open_checkouts(session, org_id)

    def _settle(self, session: Session, co: BillingCheckout, remote: dict, now: datetime) -> str:
        """Apply a Checkout session as Stripe reports it now: ``open``,
        ``expired``, ``processing`` (paid, not active yet) or ``complete``."""
        assert co.provider_session_id
        if remote.get("status") == "expired":
            billing.expire_checkout(session, PROVIDER, co.provider_session_id)
            return "expired"
        if remote.get("status") != "complete":
            return "open"
        sub_id = _id(remote.get("subscription"))
        if remote.get("payment_status") == "unpaid" or sub_id is None:
            return "processing"
        billing.complete_checkout(session, PROVIDER, co.provider_session_id, sub_id, _id(remote.get("customer")), now)
        outcome = billing.sync_subscription(session, self.fetch_subscription(sub_id), billing.snapshot_time(now), now)
        return "processing" if outcome == "not_paid" else "complete"

    def confirm_checkout(self, session: Session, org_id: uuid.UUID, now: datetime) -> str:
        """Where the organization's latest checkout stands, asking Stripe if no
        webhook has settled it. The caller holds the organization's row lock."""
        co = session.execute(select(BillingCheckout).where(
            BillingCheckout.org_id == org_id, BillingCheckout.provider == PROVIDER,
            BillingCheckout.provider_session_id.is_not(None))
            .order_by(BillingCheckout.created_at.desc()).limit(1)).scalar_one_or_none()
        if co is None:
            return "none"
        if co.status == "expired":
            return "expired"
        if co.status == "completed":
            sub = billing.org_subscription(session, org_id)
            active = billing.has_provider_subscription(sub) and sub.provider_synced_at is not None
            if active:
                return "complete"
        self.ensure_prices(session)
        return self._settle(session, co, self.checkout_session(co.provider_session_id), now)  # type: ignore[arg-type]

    def portal_url(self, org_id: uuid.UUID, customer_id: str) -> str:
        """Customer Portal: payment methods, invoices and cancellation."""
        params = {"customer": customer_id, "return_url": self._url(org_id, "portal")}
        if self.settings.stripe_portal_configuration:
            params["configuration"] = self.settings.stripe_portal_configuration
        return self.api.create_portal_session(params)["url"]

    # -- changes to a live subscription
    def _apply(self, session: Session, sub: Subscription, params: dict, key: str, now: datetime) -> dict:
        assert sub.provider_subscription_id
        self._require_webhooks()
        params = {**params, "proration_behavior": "always_invoice", "payment_behavior": "pending_if_incomplete",
                  "expand": ["latest_invoice"]}
        try:
            result = self.api.update_subscription(sub.provider_subscription_id, params, idempotency_key=key)
        except BillingError as exc:
            if exc.code == "change_already_submitted":
                # The first try reached Stripe but its answer was lost. Applying
                # it again could charge twice: take over Stripe's state instead.
                billing.sync_subscription(session, self.fetch_subscription(sub.provider_subscription_id),
                                          billing.snapshot_time(now), now)
                session.commit()
            raise
        if result.get("pending_update"):
            invoice = result.get("latest_invoice") or {}
            return {"status": "action_required",
                    "url": invoice.get("hosted_invoice_url") if isinstance(invoice, dict) else None}
        # Paid (or nothing to pay): the response is Stripe's current state.
        billing.sync_subscription(session, subscription_snapshot(result), billing.snapshot_time(now), now)
        return {"status": "applied", "url": None}

    def _release_schedule(self, sub: Subscription) -> None:
        if sub.provider_schedule_id:
            self.api.release_schedule(sub.provider_schedule_id)
            sub.provider_schedule_id = None

    def upgrade(self, session: Session, sub: Subscription, target: Plan, now: datetime,
                request_key: str) -> dict:
        self.ensure_prices(session)
        assert sub.provider_subscription_id
        current = self.api.retrieve_subscription(sub.provider_subscription_id)
        plan_item = self._plan_item(session, current)
        price = self._plan_price(target)
        if sub.provider_schedule_id:
            # The upgrade replaces a scheduled downgrade. Stripe has dropped it
            # from here on, so ours goes too, even if the payment then fails.
            self._release_schedule(sub)
            change = lifecycle.scheduled_change(session, sub.org_id, lock=True)
            if change is not None:
                change.status = "canceled"
            session.flush()
        try:
            return self._apply(session, sub, {"items": [{"id": plan_item["id"], "price": price}]},
                               f"upgrade:{sub.id}:{target.id}:{request_key}", now)
        except BillingError:
            session.commit()
            raise

    def add_addons(self, session: Session, sub: Subscription, addons: list[tuple[Addon, int]], now: datetime,
                   request_key: str) -> dict:
        self.ensure_prices(session)
        assert sub.provider_subscription_id
        current = self.api.retrieve_subscription(sub.provider_subscription_id)
        by_price = {_id(i.get("price")): i for i in current["items"]["data"]}
        items = []
        for addon, qty in addons:
            price = self._addon_price(addon)
            if price in by_price:
                items.append({"id": by_price[price]["id"], "quantity": int(by_price[price]["quantity"]) + qty})
            else:
                items.append({"price": price, "quantity": qty})
        return self._apply(session, sub, {"items": items}, f"addons:{sub.id}:{request_key}", now)

    def _plan_item(self, session: Session, sub_obj: dict) -> dict:
        """The subscription item whose price maps to a plan."""
        for item in sub_obj["items"]["data"]:
            row = session.execute(select(ProviderPrice).where(
                ProviderPrice.provider == PROVIDER, ProviderPrice.provider_price_id == _id(item.get("price")))
            ).scalar_one_or_none()
            if row is not None and row.plan_id is not None:
                return item
        raise BillingError("plan_item_missing", "the subscription has no plan item", 409)

    def schedule_downgrade(self, session: Session, sub: Subscription, target: Plan) -> None:
        """Switch the plan price at the end of the current period (no
        proration). Add-on items carry over."""
        self.ensure_prices(session)
        assert sub.provider_subscription_id
        current = self.api.retrieve_subscription(sub.provider_subscription_id)
        snap = subscription_snapshot(current)
        plan_item = self._plan_item(session, current)
        schedule = (self.api.retrieve_schedule(sub.provider_schedule_id) if sub.provider_schedule_id
                    else self.api.create_schedule(sub.provider_subscription_id))
        now_items = [{"price": i.price_id, "quantity": i.quantity} for i in snap.items]
        next_items = [{"price": self._plan_price(target), "quantity": 1}] + [
            {"price": i.price_id, "quantity": i.quantity} for i in snap.items if i.item_id != plan_item["id"]]
        start = (schedule.get("current_phase") or {}).get("start_date") or int(snap.period_start.timestamp())
        assert snap.period_end is not None
        self.api.update_schedule(schedule["id"], {
            "end_behavior": "release",
            # Kept on explicitly, so a downgrade cannot stop tax collection.
            **({"default_settings": {"automatic_tax": {"enabled": True}}} if self.tax_added else {}),
            "phases": [
                {"items": now_items, "start_date": start, "end_date": int(snap.period_end.timestamp())},
                {"items": next_items, "proration_behavior": "none", "duration": {"interval": "month"}},
            ],
        })
        sub.provider_schedule_id = schedule["id"]
        session.flush()

    def cancel_downgrade(self, session: Session, sub: Subscription) -> None:
        self._release_schedule(sub)
        session.flush()

    def fetch_subscription(self, subscription_id: str) -> SubscriptionSnapshot:
        return subscription_snapshot(self.api.retrieve_subscription(subscription_id))


def build_gateway(settings: Settings, api: StripeApi | None = None) -> StripeGateway | None:
    """The configured gateway, or None when billing is not configured.
    A live key works only with a complete live configuration."""
    key = settings.stripe_secret_key
    if not key:
        return None
    if not key.startswith((*TEST_KEY_PREFIXES, *LIVE_KEY_PREFIXES)):
        raise RuntimeError("COMI_STRIPE_SECRET_KEY must be a secret or restricted key (sk_ or rk_)")
    found = live_problems(settings)
    if found:
        raise UnsafeProductionConfig("Stripe payments are not ready:\n- " + "\n- ".join(found))
    entries = billing.parse_price_map(settings.stripe_prices)
    return StripeGateway(api or SdkStripeApi(key), settings, entries)


def reconcile(session: Session, gateway: StripeGateway, now: datetime, limit: int = 200) -> int:
    """Re-read live subscriptions and unfinished checkouts from Stripe and
    apply them (catches missed or misordered webhooks). Returns changes."""
    gateway.ensure_prices(session)
    changed = 0
    open_checkouts = session.execute(
        select(BillingCheckout.provider_session_id).where(
            BillingCheckout.provider == PROVIDER, BillingCheckout.status == "open",
            BillingCheckout.provider_session_id.is_not(None), BillingCheckout.created_at < now - timedelta(minutes=5))
        .order_by(BillingCheckout.created_at).limit(limit)
    ).scalars().all()
    for session_id in open_checkouts:
        try:
            remote = gateway.checkout_session(session_id)  # type: ignore[arg-type]
            with session.begin_nested():
                co = billing.locked_checkout(session, PROVIDER, session_id)  # type: ignore[arg-type]
                if co is not None and co.status == "open":
                    changed += gateway._settle(session, co, remote, now) != "open"
        except (BillingError, stripe.StripeError) as exc:
            log.warning("reconcile of a checkout failed: %s", type(exc).__name__)
        session.commit()
    subs = session.execute(
        select(Subscription.provider_subscription_id).where(
            Subscription.provider == PROVIDER, Subscription.provider_subscription_id.is_not(None),
            Subscription.status != "canceled").limit(limit)
    ).scalars().all()
    for sub_id in subs:
        try:
            snap = gateway.fetch_subscription(sub_id)
            with session.begin_nested():
                changed += billing.sync_subscription(session, snap, billing.snapshot_time(now), now) == "synced"
        except (BillingError, stripe.StripeError) as exc:
            log.warning("reconcile of a subscription failed: %s", type(exc).__name__)
        session.commit()
    return changed
