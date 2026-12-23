"""Stripe billing: checkout, webhooks, payment grace, upgrades,
downgrades, add-ons, tenant isolation and the admin margin view.

Stripe's API is replaced by ``FakeStripe``; webhooks are signed with
Stripe's own library and go through the real verification path."""

from __future__ import annotations

import copy
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import stripe
from sqlalchemy import func, select, update

from comi_api.billing import get_billing
from comi_api.main import app
from comi_core.db import session_scope
from comi_core.models import (
    AuditLog, BillingCheckout, BillingDispute, BillingEvent, BillingInvoice, CostAllocation, FetchRun, Plan, PlanChange,
    Subscription, utcnow,
)
from comi_worker import billing as domain
from comi_worker.pipeline import register_source
from comi_worker.scheduler import plan_due
from comi_worker.stripe_billing import StripeGateway, build_gateway, reconcile, retry_failed

from .api_helpers import PASSWORD, add_member, create_org, new_client, register

SECRET = "whsec_test_comi"
PRICES = ("price_starter=plan:starter@1,price_growth=plan:growth@1,price_business=plan:business@1,"
          "price_agency=plan:agency@1,price_seat=addon:extra_seat@1,price_pages=addon:page_slots_25@1,"
          "price_checks=addon:checks_1000@1")
DAY = 86400


class FakeStripe:
    """In-memory stand-in for the Stripe API calls the gateway makes."""

    def __init__(self, live: bool = False) -> None:
        self.mode = "live" if live else "test"
        self.subs: dict[str, dict] = {}
        self.calls: list[tuple[str, object]] = []
        self.sessions: dict[str, dict] = {}
        self.invoices: dict[str, str] = {}  # payment intent -> invoice
        self.keys: dict[str, str] = {}  # idempotency key -> parameters, as Stripe keeps them
        self.require_action = False
        self.lose_answer = False  # apply the next update, then fail as if the connection dropped
        self.n = 0

    def _next(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}_{self.n}"

    def create_checkout_session(self, params, idempotency_key):
        self.calls.append(("checkout", {**params, "_key": idempotency_key}))
        sid = self._next(f"cs_{self.mode}")
        self.sessions[sid] = {"id": sid, "status": "open", "payment_status": "unpaid", "subscription": None,
                              "customer": None}
        return {"id": sid, "url": f"https://checkout.stripe.test/{sid}"}

    def pay(self, session_id: str, org_id: str, items, sub_id: str = "sub_test_1") -> dict:
        """The customer pays on the hosted page."""
        self.subs[sub_id] = sub_obj(sub_id, org_id, items)
        self.sessions[session_id].update(status="complete", payment_status="paid", subscription=sub_id,
                                         customer="cus_test_1")
        return self.sessions[session_id]

    def retrieve_checkout_session(self, session_id):
        if session_id not in self.sessions:
            raise domain.BillingError("provider_object_missing", "unknown", 502)
        return copy.deepcopy(self.sessions[session_id])

    def expire_checkout_session(self, session_id):
        self.calls.append(("expire", session_id))
        if self.sessions[session_id]["status"] != "open":
            raise domain.BillingError("billing_provider_error", "not open", 502)
        self.sessions[session_id]["status"] = "expired"
        return copy.deepcopy(self.sessions[session_id])

    def invoice_for_payment(self, payment_intent):
        return self.invoices.get(payment_intent)

    def create_portal_session(self, params):
        self.calls.append(("portal", params))
        return {"url": "https://billing.stripe.test/session"}

    def retrieve_subscription(self, subscription_id):
        return copy.deepcopy(self.subs[subscription_id])

    def update_subscription(self, subscription_id, params, idempotency_key):
        self.calls.append(("update", params))
        if self.keys.setdefault(idempotency_key, json.dumps(params, sort_keys=True)) != json.dumps(params, sort_keys=True):
            raise domain.BillingError("change_already_submitted", "already sent", 409)
        sub = self.subs[subscription_id]
        if self.require_action:
            return {**copy.deepcopy(sub), "pending_update": {"expires_at": 0},
                    "latest_invoice": {"hosted_invoice_url": "https://invoice.stripe.test/pay"}}
        items = sub["items"]["data"]
        for change in params["items"]:
            if "id" in change:
                item = next(i for i in items if i["id"] == change["id"])
                if "price" in change:
                    item["price"] = {"id": change["price"]}
                if "quantity" in change:
                    item["quantity"] = change["quantity"]
            else:
                items.append(_item(change["price"], change["quantity"], sub))
        if self.lose_answer:
            self.lose_answer = False
            raise domain.BillingError("billing_provider_unavailable", "connection lost", 503)
        return copy.deepcopy(sub)

    def create_schedule(self, subscription_id):
        self.calls.append(("schedule_create", subscription_id))
        start = self.subs[subscription_id]["items"]["data"][0]["current_period_start"]
        return {"id": "sub_sched_1", "current_phase": {"start_date": start}}

    def retrieve_schedule(self, schedule_id):
        return {"id": schedule_id, "current_phase": {"start_date": 0}}

    def update_schedule(self, schedule_id, params):
        self.calls.append(("schedule_update", params))
        return {"id": schedule_id}

    def release_schedule(self, schedule_id):
        self.calls.append(("schedule_release", schedule_id))
        return {"id": schedule_id}


def _item(price: str, qty: int, sub: dict) -> dict:
    first = sub["items"]["data"][0] if sub["items"]["data"] else {}
    return {"id": f"si_{price}_{uuid.uuid4().hex[:6]}", "price": {"id": price}, "quantity": qty,
            "current_period_start": first.get("current_period_start"),
            "current_period_end": first.get("current_period_end")}


def sub_obj(sub_id: str, org_id: str, items: list[tuple[str, int]], status: str = "active",
            start: int | None = None, days: int = 30) -> dict:
    start = start or int(time.time()) - DAY
    obj = {"id": sub_id, "object": "subscription", "customer": "cus_test_1", "status": status,
           "metadata": {"org_id": org_id}, "cancel_at_period_end": False, "canceled_at": None, "schedule": None,
           "items": {"data": []}}
    for price, qty in items:  # newer API versions keep the period on items
        obj["items"]["data"].append({"id": f"si_{price}", "price": {"id": price}, "quantity": qty,
                                     "current_period_start": start, "current_period_end": start + days * DAY})
    return obj


def invoice_obj(inv_id: str, sub_id: str, org_id: str, amount: int, tax: int = 0) -> dict:
    return {"id": inv_id, "object": "invoice", "customer": "cus_test_1", "currency": "usd",
            "amount_due": amount, "amount_paid": amount, "total": amount, "total_excluding_tax": amount - tax,
            "billing_reason": "subscription_cycle", "created": int(time.time()) - 60,
            "period_start": int(time.time()) - DAY, "period_end": int(time.time()) + 29 * DAY,
            "parent": {"subscription_details": {"subscription": sub_id, "metadata": {"org_id": org_id}}}}


def event(kind: str, obj: dict, created: int | None = None, event_id: str | None = None) -> dict:
    return {"id": event_id or f"evt_{uuid.uuid4().hex}", "object": "event", "type": kind, "livemode": False,
            "created": created or int(time.time()), "data": {"object": obj}}


def deliver(ev: dict, secret: str = SECRET, timestamp: int | None = None, body: str | None = None):
    payload = body if body is not None else json.dumps(ev)
    header = stripe.WebhookSignature.generate_signature_header(
        json.dumps(ev) if body is not None else payload, secret, timestamp)
    return new_client().post("/v1/webhooks/billing", content=payload,
                             headers={"stripe-signature": header, "content-type": "application/json"})


@pytest.fixture
def fake_stripe(api):
    fake = FakeStripe()
    settings = api.model_copy(update={"stripe_secret_key": "sk_test_comi", "stripe_webhook_secret": SECRET,
                                      "stripe_prices": PRICES})
    gateway = build_gateway(settings, api=fake)
    assert isinstance(gateway, StripeGateway)
    app.dependency_overrides[get_billing] = lambda: gateway
    yield fake
    app.dependency_overrides.pop(get_billing, None)


def go_live(fake: FakeStripe, org_id: str, plan: str = "growth", extra: list[tuple[str, int]] | None = None,
            sub_id: str = "sub_test_1") -> dict:
    """An org with a paid Stripe subscription, set up through webhooks."""
    obj = sub_obj(sub_id, org_id, [(f"price_{plan}", 1), *(extra or [])])
    fake.subs[sub_id] = obj
    r = deliver(event("customer.subscription.created", obj, created=int(time.time()) - 30))
    assert r.status_code == 200 and r.json()["outcome"] == "synced", r.json()
    return obj


def sub_row(org_id: str) -> Subscription:
    with session_scope() as db:
        return db.execute(select(Subscription).where(Subscription.org_id == uuid.UUID(org_id))).scalar_one()


def limits(owner, org_id: str) -> dict:
    return owner.get(f"/v1/orgs/{org_id}/subscription").json()["effective_limits"]


# ------------------------------------------------------------- webhooks


def test_webhook_signature_failures_store_nothing(api, fake_stripe):
    ev = event("invoice.paid", {"id": "in_x"})
    tampered = json.dumps({**ev, "type": "customer.subscription.deleted"})
    for r in (
        deliver(ev, body=tampered),                                     # body changed after signing
        deliver(ev, secret="whsec_wrong"),                              # wrong secret
        deliver(ev, timestamp=int(time.time()) - 3600),                 # replay outside the 5 min window
        new_client().post("/v1/webhooks/billing", content=json.dumps(ev)),  # no signature
    ):
        assert r.status_code == 400 and r.json()["code"] == "invalid_signature"
    with session_scope() as db:
        assert db.execute(select(func.count()).select_from(BillingEvent)).scalar_one() == 0
    assert deliver(ev).status_code == 200  # the same event, correctly signed


def test_webhook_without_provider_is_503(api):
    r = new_client().post("/v1/webhooks/billing", content=b"{}", headers={"stripe-signature": "t=1,v1=x"})
    assert r.status_code == 503 and r.json()["code"] == "billing_not_configured"


LIVE = {"env": "production", "stripe_secret_key": "sk_live_abc", "stripe_live_payments": True,
        "stripe_webhook_secret": SECRET, "stripe_prices": PRICES, "stripe_portal_configuration": "bpc_1",
        "stripe_tax": "automatic", "stripe_require_terms": True, "app_base_url": "https://compeior.example"}


def use_gateway(settings, fake) -> StripeGateway:
    gateway = build_gateway(settings, api=fake)
    app.dependency_overrides[get_billing] = lambda: gateway
    return gateway


@pytest.fixture
def live_stripe(api):
    fake = FakeStripe(live=True)
    use_gateway(api.model_copy(update=LIVE), fake)
    yield fake
    app.dependency_overrides.pop(get_billing, None)


@pytest.mark.parametrize("change", [
    {"stripe_live_payments": False}, {"env": "development"}, {"stripe_tax": ""}, {"stripe_require_terms": False},
    {"stripe_portal_configuration": ""}, {"stripe_secret_key": "pk_live_abc"},
    {"stripe_secret_key": "sk_test_abc"},  # "live" with a test key would hand out plans for test cards
])
def test_live_payments_need_the_whole_configuration(api, change):
    with pytest.raises(RuntimeError):
        build_gateway(api.model_copy(update={**LIVE, **change}), api=FakeStripe())


def test_live_checkout_taxes_asks_consent_and_activates(api, live_stripe):
    owner = register()
    org_id = create_org(owner)
    session_id = checkout(owner, org_id)
    params = live_stripe.calls[-1][1]
    assert params["automatic_tax"] == {"enabled": True} and params["tax_id_collection"] == {"enabled": True}
    assert params["consent_collection"] == {"terms_of_service": "required"}
    assert "https://compeior.example/refunds" in params["custom_text"]["terms_of_service_acceptance"]["message"]
    live_stripe.pay(session_id, org_id, [("price_growth", 1)])
    body = owner.post(f"/v1/orgs/{org_id}/billing/checkout/confirm").json()
    assert body["status"] == "complete"
    billing = owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]
    assert billing["test_mode"] is False and billing["tax_added"] is True

    forged = event("customer.subscription.deleted", live_stripe.subs["sub_test_1"])  # livemode false
    assert deliver(forged).json()["outcome"] == "wrong_mode_event"
    assert sub_row(org_id).status == "active"
    real = event("customer.subscription.deleted", {**live_stripe.subs["sub_test_1"], "status": "canceled"},
                 created=int(time.time()) + 5)
    assert deliver({**real, "livemode": True}).json()["outcome"] == "synced"


def test_a_plan_bought_with_a_test_card_cannot_reach_live(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    fake_stripe.pay(checkout(owner, org_id), org_id, [("price_agency", 1)])
    assert owner.post(f"/v1/orgs/{org_id}/billing/checkout/confirm").json()["status"] == "complete"

    use_gateway(api.model_copy(update=LIVE), FakeStripe(live=True))
    other = register()
    r = other.post(f"/v1/orgs/{create_org(other)}/billing/checkout", json={})
    assert r.status_code == 503 and r.json()["code"] == "billing_mode_mismatch"


def test_live_events_are_ignored_in_test_mode(api, fake_stripe):
    assert deliver({**event("invoice.paid", {"id": "in_live"}), "livemode": True}).json()["outcome"] == "wrong_mode_event"
    owner = register()
    checkout(owner, create_org(owner))  # and an ignored one doesn't switch billing off


# ------------------------------------------------------ checkout and activation


def test_checkout_then_webhooks_activate_the_subscription(api, fake_stripe):
    owner = register()
    org_id = create_org(owner, seats=3)
    admin = add_member(owner, org_id, "admin")
    path = f"/v1/orgs/{org_id}/billing/checkout"
    body = {"plan_code": "growth", "addons": {"extra_seat": 2}}
    assert admin.post(path, json=body).status_code == 403  # billing is Owner only
    r = owner.post(path, json=body)
    assert r.status_code == 202 and r.json()["status"] == "redirect"
    assert r.json()["checkout_url"].startswith("https://checkout.stripe.test/")
    _, params = fake_stripe.calls[-1]
    assert params["line_items"] == [{"price": "price_growth", "quantity": 1}, {"price": "price_seat", "quantity": 2}]
    assert params["client_reference_id"] == org_id
    assert params["subscription_data"]["metadata"] == {"org_id": org_id}
    assert not any("payment_method_data" in k or "number" in k for k in params)  # card details are typed on Stripe
    assert limits(owner, org_id)["seats"] == 3  # nothing changes before payment

    session_id = r.json()["checkout_url"].rsplit("/", 1)[1]
    done = deliver(event("checkout.session.completed", {
        "id": session_id, "object": "checkout.session", "mode": "subscription", "subscription": "sub_test_1",
        "customer": "cus_test_1", "metadata": {"org_id": org_id}}))
    assert done.json()["outcome"] == "completed"
    obj = sub_obj("sub_test_1", org_id, [("price_growth", 1), ("price_seat", 2)], status="incomplete")
    assert deliver(event("customer.subscription.created", obj)).json()["outcome"] == "not_paid"
    assert limits(owner, org_id)["seats"] == 3
    obj["status"] = "active"
    assert deliver(event("customer.subscription.updated", obj)).json()["outcome"] == "synced"
    sub = owner.get(f"/v1/orgs/{org_id}/subscription").json()
    assert sub["plan"]["code"] == "growth" and sub["status"] == "active"
    assert sub["effective_limits"]["seats"] == 5 + 2
    assert sub["billing"]["has_provider_subscription"] and sub["billing"]["portal_available"]
    assert sub["billing"]["state"] == "ok"

    assert owner.post(path, json={}).json()["code"] == "subscription_exists"
    portal = owner.post(f"/v1/orgs/{org_id}/billing/portal")
    assert portal.status_code == 200 and portal.json()["url"].startswith("https://billing.stripe.test/")
    with session_scope() as db:
        co = db.execute(select(BillingCheckout)).scalar_one()
        assert co.status == "completed" and co.addons == {"extra_seat": 2}
        actions = set(db.execute(select(AuditLog.action).where(AuditLog.org_id == uuid.UUID(org_id))).scalars())
    assert {"billing.checkout_started", "billing.checkout_completed", "subscription.upgraded",
            "billing.addons_synced", "billing.portal_opened"} <= actions


def test_duplicate_and_out_of_order_events(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    now = int(time.time())
    older = event("customer.subscription.updated", sub_obj("sub_test_1", org_id, [("price_growth", 1)]),
                  created=now - 120)
    newer = event("customer.subscription.updated", sub_obj("sub_test_1", org_id, [("price_business", 1)]),
                  created=now - 60)
    first = deliver(newer)
    again = deliver(newer)  # the provider redelivers
    assert first.json() == {"received": True, "status": "processed", "outcome": "synced", "duplicate": False}
    assert again.json()["duplicate"] is True
    assert deliver(older).json()["outcome"] == "stale"  # arrives late: ignored
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "business"
    with session_scope() as db:
        upgrades = db.execute(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "subscription.upgraded")).scalar_one()
        assert upgrades == 1  # one state transition despite the duplicate

    # Invoice events out of order: "paid" is final.
    inv = invoice_obj("in_1", "sub_test_1", org_id, 9900)
    assert deliver(event("invoice.paid", inv, created=now - 30)).json()["outcome"] == "paid"
    assert deliver(event("invoice.payment_failed", inv, created=now - 90)).json()["outcome"] == "already_paid"
    sub = owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]
    assert sub["state"] == "ok" and sub["payment_failed_at"] is None


def test_failed_processing_is_stored_and_retried(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    ev = event("customer.subscription.updated", sub_obj("sub_test_1", org_id, [("price_unknown", 1)]))
    r = deliver(ev)
    assert r.status_code == 500 and r.json()["code"] == "billing_event_failed"
    with session_scope() as db:
        row = db.execute(select(BillingEvent)).scalar_one()
        assert row.status == "failed" and row.outcome == "unknown_price" and row.payload["id"] == ev["id"]
    # Once the price is mapped, the provider's redelivery succeeds.
    gateway = app.dependency_overrides[get_billing]()
    gateway.entries.append(domain.PriceEntry("price_unknown", "plan", "agency", 1))
    gateway._mapped = False
    assert deliver(ev).json()["outcome"] == "synced"
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "agency"


# ------------------------------------------------------ paying safely


def checkout(owner, org_id: str, **body):
    r = owner.post(f"/v1/orgs/{org_id}/billing/checkout", json=body)
    assert r.status_code == 202, r.json()
    return r.json()["checkout_url"].rsplit("/", 1)[1]


def confirm(owner, org_id: str) -> str:
    r = owner.post(f"/v1/orgs/{org_id}/billing/checkout/confirm")
    assert r.status_code == 200, r.json()
    return r.json()["status"]


def test_checkout_session_parameters(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    checkout(owner, org_id, plan_code="growth")
    _, params = fake_stripe.calls[-1]
    assert params["allowed_payment_method_types"] == ["card"]
    assert params["billing_address_collection"] == "required"
    assert params["adaptive_pricing"] == {"enabled": False}
    assert params["customer_email"] == owner.email
    assert 1800 < params["expires_at"] - time.time() <= 2100
    unverified = register(verify=False)
    checkout(unverified, create_org(unverified))
    assert "customer_email" not in fake_stripe.calls[-1][1]  # never vouch for an address nobody proved


def test_only_one_checkout_can_be_paid(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    first = checkout(owner, org_id, plan_code="growth")
    second = checkout(owner, org_id, plan_code="growth")  # another tab
    assert fake_stripe.sessions[first]["status"] == "expired" and fake_stripe.sessions[second]["status"] == "open"

    # The second is paid, its webhook has not arrived, and the owner tries again.
    fake_stripe.pay(second, org_id, [("price_growth", 1)])
    r = owner.post(f"/v1/orgs/{org_id}/billing/checkout", json={"plan_code": "business"})
    assert r.status_code == 409 and r.json()["code"] == "checkout_already_paid"
    sub = owner.get(f"/v1/orgs/{org_id}/subscription").json()  # and the paid plan is on already
    assert sub["plan"]["code"] == "growth" and sub["billing"]["has_provider_subscription"]
    assert owner.post(f"/v1/orgs/{org_id}/billing/checkout", json={}).json()["code"] == "subscription_exists"


def test_checkout_of_another_stripe_account_does_not_block_paying(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    old = checkout(owner, org_id)
    del fake_stripe.sessions[old]  # the key now belongs to another account
    checkout(owner, org_id)
    with session_scope() as db:
        assert db.execute(select(BillingCheckout.status).where(
            BillingCheckout.provider_session_id == old)).scalar_one() == "expired"


def test_payment_made_while_the_page_is_being_closed(api, fake_stripe, monkeypatch):
    owner = register()
    org_id = create_org(owner)
    sid = checkout(owner, org_id, plan_code="growth")
    expire = fake_stripe.expire_checkout_session

    def paid_just_before(session_id):
        fake_stripe.pay(sid, org_id, [("price_growth", 1)])
        return expire(session_id)

    monkeypatch.setattr(fake_stripe, "expire_checkout_session", paid_just_before)
    r = owner.post(f"/v1/orgs/{org_id}/billing/checkout", json={"plan_code": "growth"})
    assert r.json()["code"] == "checkout_already_paid"
    assert sum(kind == "checkout" for kind, _ in fake_stripe.calls) == 1


def test_confirm_applies_a_paid_checkout_before_the_webhook(api, fake_stripe):
    owner = register()
    org_id = create_org(owner, seats=3)
    admin = add_member(owner, org_id, "admin")
    assert admin.post(f"/v1/orgs/{org_id}/billing/checkout/confirm").status_code == 403
    assert register().post(f"/v1/orgs/{org_id}/billing/checkout/confirm").status_code == 404
    assert confirm(owner, org_id) == "none"
    sid = checkout(owner, org_id, plan_code="growth")
    assert confirm(owner, org_id) == "open"  # opening ?billing=success by hand grants nothing
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "starter"
    fake_stripe.pay(sid, org_id, [("price_growth", 1)])
    assert confirm(owner, org_id) == "complete"
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "growth"
    # The webhooks arrive afterwards and change nothing.
    late = deliver(event("checkout.session.completed", {**fake_stripe.sessions[sid], "mode": "subscription"}))
    assert late.json()["outcome"] == "already_completed"
    assert confirm(owner, org_id) == "complete"


def test_missed_checkout_webhook_is_reconciled(api, fake_stripe):
    owner, other = register(), register()
    org_id, other_org = create_org(owner), create_org(other)
    paid, left = checkout(owner, org_id, plan_code="growth"), checkout(other, other_org)
    fake_stripe.pay(paid, org_id, [("price_growth", 1)])
    fake_stripe.sessions[left]["status"] = "expired"
    gateway = app.dependency_overrides[get_billing]()
    with session_scope() as db:
        assert reconcile(db, gateway, utcnow()) == 0  # webhooks get a few minutes first
        assert reconcile(db, gateway, utcnow() + timedelta(minutes=10)) >= 2
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "growth"
    with session_scope() as db:
        assert dict(db.execute(select(BillingCheckout.provider_session_id, BillingCheckout.status)).all()) == {
            paid: "completed", left: "expired"}


def test_expired_and_unpaid_checkout_events(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    sid = checkout(owner, org_id)
    obj = {"id": sid, "mode": "subscription", "subscription": "sub_x", "customer": "cus_x"}
    assert deliver(event("checkout.session.completed", {**obj, "payment_status": "unpaid"})).json()["outcome"] == "not_paid"
    assert sub_row(org_id).provider_subscription_id is None
    assert deliver(event("checkout.session.expired", obj)).json()["outcome"] == "expired"
    assert confirm(owner, org_id) == "expired"


def test_lost_answer_never_adds_an_addon_twice(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    go_live(fake_stripe, org_id, "growth")
    path, key = f"/v1/orgs/{org_id}/billing/addons", {"idempotency-key": "buy-seat-1"}
    fake_stripe.lose_answer = True  # Stripe applies and charges, the answer is lost
    r = owner.post(path, json={"code": "extra_seat", "quantity": 1}, headers=key)
    assert r.status_code == 503 and r.json()["code"] == "billing_provider_unavailable"
    r = owner.post(path, json={"code": "extra_seat", "quantity": 1}, headers=key)  # the client retries
    assert r.status_code == 409 and r.json()["code"] == "change_already_submitted"
    seats = [i["quantity"] for i in fake_stripe.subs["sub_test_1"]["items"]["data"] if i["price"]["id"] == "price_seat"]
    assert seats == [1]
    assert limits(owner, org_id)["seats"] == 5 + 1  # and what was paid for is on


def test_retired_plan_versions_are_not_sold(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    with session_scope() as db:
        old = db.execute(select(Plan).where(Plan.code == "growth")).scalar_one()
        columns = {c.name: getattr(old, c.name) for c in Plan.__table__.columns if c.name not in ("id", "created_at")}
        new = Plan(**{**columns, "version": 2, "price_minor": 5900})
        db.add(new)
        db.flush()
        new_id = new.id
    try:
        for path in ("billing/checkout", "subscription/plan-change"):
            r = owner.post(f"/v1/orgs/{org_id}/{path}", json={"plan_code": "growth", "plan_version": 1})
            assert r.status_code == 409 and r.json()["code"] == "plan_not_available"
        assert not fake_stripe.calls
    finally:
        with session_scope() as db:  # plans survive the between-test wipe
            db.delete(db.get(Plan, new_id))


def test_nothing_is_sold_without_a_webhook_secret(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    gateway = build_gateway(api.model_copy(update={"stripe_secret_key": "sk_test_x", "stripe_webhook_secret": "",
                                                   "stripe_prices": PRICES}), api=fake_stripe)
    app.dependency_overrides[get_billing] = lambda: gateway
    r = owner.post(f"/v1/orgs/{org_id}/billing/checkout", json={})
    assert r.status_code == 503 and r.json()["code"] == "billing_not_configured" and not fake_stripe.calls


def test_webhook_secret_rotation_and_body_limit(api, fake_stripe):
    gateway = app.dependency_overrides[get_billing]()
    gateway.settings = gateway.settings.model_copy(update={"stripe_webhook_secret": f"whsec_new, {SECRET}"})
    ev = event("customer.updated", {"id": "cus_1"})
    assert deliver(ev).status_code == 200 and deliver(ev, secret="whsec_new").status_code == 200
    assert deliver(ev, secret="whsec_other").status_code == 400
    r = new_client().post("/v1/webhooks/billing", content=b"x" * 1_000_001, headers={"stripe-signature": "t=1,v1=x"})
    assert r.status_code == 413 and r.json()["code"] == "payload_too_large"


def test_billing_requests_are_rate_limited(api, fake_stripe, monkeypatch):
    monkeypatch.setattr(api, "billing_rate_per_org", "2/hour")
    owner, other = register(), register()
    org_id, other_org = create_org(owner), create_org(other)
    path = f"/v1/orgs/{org_id}/billing/checkout"
    assert [owner.post(path, json={}).status_code for _ in range(3)] == [202, 202, 429]
    checkout(other, other_org)  # someone else is not affected


def test_one_free_trial_at_a_time(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    r = owner.post("/v1/orgs", json={"name": "Another free month"})
    assert r.status_code == 409 and r.json()["code"] == "trial_limit_reached"
    go_live(fake_stripe, org_id)
    assert owner.post("/v1/orgs", json={"name": "Second team"}).status_code == 201


# ------------------------------------------------- refunds and chargebacks


def paid_org(fake: FakeStripe, amount: int = 5390, tax: int = 490):
    owner = register()
    org_id = create_org(owner)
    go_live(fake, org_id)
    assert deliver(event("invoice.paid", invoice_obj("in_1", "sub_test_1", org_id, amount, tax=tax))).json()["outcome"] == "paid"
    fake.invoices["pi_1"] = "in_1"
    return owner, org_id


def dispute(status: str, created: int, kind: str = "updated") -> dict:
    return event(f"charge.dispute.{kind}", {"id": "dp_1", "object": "dispute", "charge": "ch_1", "payment_intent": "pi_1",
                                            "amount": 5390, "currency": "usd", "reason": "fraudulent", "status": status,
                                            "created": created}, created=created)


def revenue() -> int:
    with session_scope() as db:
        return db.execute(select(BillingInvoice.revenue_minor)).scalar_one()


def test_chargeback_pauses_checks_and_purchases_until_won(api, fake_stripe):
    owner, org_id = paid_org(fake_stripe)
    now = int(time.time())
    state = lambda: owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]  # noqa: E731
    # A bank inquiry has not moved money: recorded, nothing pauses.
    assert deliver(dispute("warning_needs_response", now - 50, "created")).json()["outcome"] == "disputed"
    assert state()["state"] == "ok"
    assert deliver(dispute("needs_response", now - 40)).json()["outcome"] == "disputed"
    assert (state()["state"], state()["state_reason"]) == ("paused", "payment_disputed")
    for path, body in (("billing/addons", {"code": "extra_seat"}), ("subscription/plan-change", {"plan_code": "business"})):
        r = owner.post(f"/v1/orgs/{org_id}/{path}", json=body)
        assert r.status_code == 403 and r.json()["code"] == "payment_disputed"
    assert owner.get(f"/v1/orgs/{org_id}/events").status_code == 200  # data stays readable
    assert deliver(dispute("won", now - 20, "closed")).json()["outcome"] == "disputed"
    assert deliver(dispute("needs_response", now - 30)).json()["outcome"] == "stale"  # arrives late
    assert state()["state"] == "ok" and revenue() == 4900
    with session_scope() as db:
        assert db.execute(select(func.count()).select_from(BillingDispute)).scalar_one() == 1


def test_lost_chargeback_removes_revenue_and_needs_a_new_subscription(api, fake_stripe):
    owner, org_id = paid_org(fake_stripe)
    now = int(time.time())
    deliver(dispute("needs_response", now - 40, "created"))
    # Canceling does not get around an open dispute.
    ended = {**fake_stripe.subs["sub_test_1"], "status": "canceled", "canceled_at": now}
    deliver(event("customer.subscription.deleted", ended, created=now - 30))
    r = owner.post(f"/v1/orgs/{org_id}/billing/checkout", json={})
    assert r.status_code == 403 and r.json()["code"] == "payment_disputed"
    deliver(dispute("lost", now - 20, "closed"))
    assert revenue() == 0
    sid = checkout(owner, org_id, plan_code="growth")  # settled: a new, paid subscription starts clean
    fake_stripe.pay(sid, org_id, [("price_growth", 1)], sub_id="sub_test_2")
    assert confirm(owner, org_id) == "complete"
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]["state"] == "ok"


def test_refunds_reduce_revenue_once(api, fake_stripe):
    _owner, _org = paid_org(fake_stripe)
    charge = {"id": "ch_1", "object": "charge", "payment_intent": "pi_1", "amount": 5390, "amount_refunded": 2695}
    assert deliver(event("charge.refunded", charge)).json()["outcome"] == "refunded"
    assert revenue() == 2450  # half of 49.00, tax excluded
    assert deliver(event("charge.refunded", charge)).json()["outcome"] == "stale"
    assert deliver(event("charge.refunded", {**charge, "amount_refunded": 5390})).json()["outcome"] == "refunded"
    assert revenue() == 0
    stray = deliver(event("charge.refunded", {**charge, "payment_intent": "pi_other"}))
    assert stray.json()["outcome"] == "not_an_invoice_payment"


def test_dispute_that_cannot_be_placed_fails_and_is_retried(api, fake_stripe):
    fake_stripe.invoices["pi_1"] = "in_1"
    r = deliver(dispute("needs_response", int(time.time()) - 10, "created"))
    assert r.status_code == 500 and r.json()["details"]["outcome"] == "unknown_invoice"
    owner, org_id = paid_org(fake_stripe)  # the invoice event was late
    with session_scope() as db:
        assert retry_failed(db, utcnow(), fake_stripe) == 1
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]["state_reason"] == "payment_disputed"


def test_voided_invoice_ends_the_payment_failure(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    go_live(fake_stripe, org_id)
    inv = invoice_obj("in_r", "sub_test_1", org_id, 4900)
    deliver(event("invoice.payment_failed", inv, created=int(time.time()) - 20 * DAY))
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]["state_reason"] == "payment_overdue"
    assert deliver(event("invoice.voided", inv)).json()["outcome"] == "void"
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]["state"] == "ok"


def test_upgrade_replaces_a_scheduled_downgrade(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    go_live(fake_stripe, org_id, "business")
    path = f"/v1/orgs/{org_id}/subscription/plan-change"
    assert owner.post(path, json={"plan_code": "growth", "keep_watch_ids": []}).status_code == 201
    fake_stripe.require_action = True  # the upgrade still has to be paid
    assert owner.post(path, json={"plan_code": "agency"}).json()["status"] == "action_required"
    assert fake_stripe.calls[-2] == ("schedule_release", "sub_sched_1")
    # Stripe no longer has the downgrade, so ours must not run at the period end either.
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["pending_change"] is None


# ------------------------------------------------------ payment failure


def test_payment_failure_grace_then_paused_then_recovered(api, fake_stripe, dispatched, fixture_server):
    owner = register()
    org_id = create_org(owner, seats=3)
    viewer = add_member(owner, org_id, "viewer")
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={
        "name": "Acme", "website": fixture_server.base_url}).json()["id"]
    watch = owner.post(f"/v1/orgs/{org_id}/watches", json={
        "competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"}).json()
    go_live(fake_stripe, org_id)
    check = f"/v1/orgs/{org_id}/watches/{watch['id']}/checks"

    inv = invoice_obj("in_renewal", "sub_test_1", org_id, 4900)
    failed_at = int(time.time()) - 2 * DAY
    assert deliver(event("invoice.payment_failed", inv, created=failed_at)).json()["outcome"] == "failed"
    billing_info = owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]
    assert billing_info["state"] == "grace" and billing_info["state_reason"] == "payment_failed"
    grace_until = datetime.fromisoformat(billing_info["payment_grace_until"])
    assert grace_until == datetime.fromtimestamp(failed_at, timezone.utc) + timedelta(days=7)
    assert owner.post(check).status_code == 202  # checks continue during grace

    # Grace runs out: new checks pause, reads stay available.
    with session_scope() as db:
        plan = plan_due(db, grace_until + timedelta(minutes=1))
        assert uuid.UUID(watch["id"]) in plan.billing_paused and plan.items == []
    with session_scope() as db:
        db.execute(update(Subscription).where(Subscription.org_id == uuid.UUID(org_id)).values(
            payment_failed_at=utcnow() - timedelta(days=8), payment_grace_until=utcnow() - timedelta(days=1)))
    r = owner.post(check)
    assert r.status_code == 409 and r.json()["code"] == "billing_paused"
    assert r.json()["details"]["reason"] == "payment_overdue"
    shown = viewer.get(f"/v1/orgs/{org_id}/watches").json()[0]
    assert shown["status"] == "paused" and "payment is overdue" in shown["status_reason"]
    assert viewer.get(f"/v1/orgs/{org_id}/events").status_code == 200
    assert viewer.get(f"/v1/orgs/{org_id}/usage").status_code == 200
    assert len(owner.get(f"/v1/orgs/{org_id}/members").json()) == 2  # nobody is removed
    r = owner.post(f"/v1/orgs/{org_id}/competitors/{comp}/discover")
    assert r.status_code == 409 and r.json()["code"] == "billing_paused"

    assert deliver(event("invoice.paid", inv)).json()["outcome"] == "paid"
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]["state"] == "ok"
    assert owner.post(check).status_code == 202
    with session_scope() as db:
        topics = {r[0] for r in db.execute(select(AuditLog.action).where(AuditLog.org_id == uuid.UUID(org_id)))}
    assert {"billing.payment_failed", "billing.payment_recovered"} <= topics


def test_canceled_subscription_pauses_checks_and_keeps_data(api, fake_stripe, dispatched, fixture_server):
    owner = register()
    org_id = create_org(owner)
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "Acme"}).json()["id"]
    watch = owner.post(f"/v1/orgs/{org_id}/watches", json={
        "competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"}).json()
    obj = go_live(fake_stripe, org_id)
    obj = {**obj, "status": "canceled", "canceled_at": int(time.time())}
    assert deliver(event("customer.subscription.deleted", obj)).json()["outcome"] == "synced"
    info = owner.get(f"/v1/orgs/{org_id}/subscription").json()["billing"]
    assert info["state"] == "paused" and info["state_reason"] == "subscription_canceled"
    assert owner.post(f"/v1/orgs/{org_id}/watches/{watch['id']}/checks").json()["code"] == "billing_paused"
    assert len(owner.get(f"/v1/orgs/{org_id}/watches").json()) == 1
    # Subscribing again goes through Checkout.
    r = owner.post(f"/v1/orgs/{org_id}/billing/checkout", json={})
    assert r.status_code == 202 and r.json()["status"] == "redirect"


# ------------------------------------------------------ plan changes


def test_upgrade_applies_immediately_with_proration(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    go_live(fake_stripe, org_id, "growth")
    path = f"/v1/orgs/{org_id}/subscription/plan-change"

    fake_stripe.require_action = True  # e.g. 3-D Secure: nothing changes until paid
    r = owner.post(path, json={"plan_code": "business"})
    assert r.status_code == 202 and r.json() == {"status": "action_required",
                                                 "checkout_url": "https://invoice.stripe.test/pay"}
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "growth"

    fake_stripe.require_action = False
    r = owner.post(path, json={"plan_code": "business"})
    assert r.status_code == 200 and r.json()["status"] == "applied"
    _, params = fake_stripe.calls[-1]
    assert params["proration_behavior"] == "always_invoice"
    assert params["payment_behavior"] == "pending_if_incomplete"
    assert params["items"] == [{"id": "si_price_growth", "price": "price_business"}]
    sub = owner.get(f"/v1/orgs/{org_id}/subscription").json()
    assert sub["plan"]["code"] == "business" and sub["effective_limits"]["active_pages"] == 150


def test_trial_upgrade_goes_through_checkout(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    r = owner.post(f"/v1/orgs/{org_id}/subscription/plan-change", json={"plan_code": "growth"})
    assert r.status_code == 202 and r.json()["status"] == "redirect"
    assert fake_stripe.calls[-1][1]["line_items"] == [{"price": "price_growth", "quantity": 1}]


def test_downgrade_is_scheduled_at_cycle_end_with_the_provider(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    obj = go_live(fake_stripe, org_id, "business", extra=[("price_checks", 1)])
    path = f"/v1/orgs/{org_id}/subscription/plan-change"
    r = owner.post(path, json={"plan_code": "growth", "keep_watch_ids": []})
    assert r.status_code == 201 and r.json()["status"] == "scheduled"
    kind, params = fake_stripe.calls[-1]
    assert kind == "schedule_update"
    now_phase, next_phase = params["phases"]
    assert now_phase["end_date"] == obj["items"]["data"][0]["current_period_end"]
    assert next_phase["items"] == [{"price": "price_growth", "quantity": 1}, {"price": "price_checks", "quantity": 1}]
    assert next_phase["proration_behavior"] == "none"
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "business"

    assert owner.delete(path).status_code == 200
    assert fake_stripe.calls[-1] == ("schedule_release", "sub_sched_1")
    assert sub_row(org_id).provider_schedule_id is None
    assert owner.post(path, json={"plan_code": "growth", "keep_watch_ids": []}).status_code == 201

    # At the period end Stripe switches the price; our scheduled change (with
    # the owner's selection) is the one applied.
    start = obj["items"]["data"][0]["current_period_end"]
    switched = sub_obj("sub_test_1", org_id, [("price_growth", 1), ("price_checks", 1)], start=start)
    assert deliver(event("customer.subscription.updated", switched)).json()["outcome"] == "synced"
    sub = owner.get(f"/v1/orgs/{org_id}/subscription").json()
    assert sub["plan"]["code"] == "growth"
    assert sub["effective_limits"]["checks_per_cycle"] == 3000 + 1000  # the add-on carried over
    with session_scope() as db:
        changes = db.execute(select(PlanChange.status, PlanChange.keep_watch_ids)).all()
    assert ("applied", []) in changes and not any(s == "scheduled" for s, _ in changes)


def test_downgrade_made_at_the_provider_applies_the_rule(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    go_live(fake_stripe, org_id, "business")
    lower = sub_obj("sub_test_1", org_id, [("price_starter", 1)])
    assert deliver(event("customer.subscription.updated", lower)).json()["outcome"] == "synced"
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "starter"
    with session_scope() as db:
        assert db.execute(select(AuditLog).where(
            AuditLog.action == "billing.provider_initiated_downgrade")).scalar_one()


# ------------------------------------------------------------ add-ons


def test_addon_purchase_and_entitlements(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    path = f"/v1/orgs/{org_id}/billing/addons"
    # Without a subscription: Checkout for the current plan plus the add-on.
    r = owner.post(path, json={"code": "page_slots_25", "quantity": 2})
    assert r.status_code == 202 and r.json()["status"] == "redirect"
    assert fake_stripe.calls[-1][1]["line_items"] == [{"price": "price_starter", "quantity": 1},
                                                      {"price": "price_pages", "quantity": 2}]
    go_live(fake_stripe, org_id, "growth")
    before = limits(owner, org_id)
    r = owner.post(path, json={"code": "page_slots_25", "quantity": 2})
    assert r.status_code == 200 and r.json()["status"] == "applied"
    after = limits(owner, org_id)
    assert after["active_pages"] == before["active_pages"] + 50
    assert after["checks_per_cycle"] == before["checks_per_cycle"]  # page slots add no checks
    r = owner.post(path, json={"code": "page_slots_25", "quantity": 1})
    assert r.status_code == 200
    _, params = fake_stripe.calls[-1]
    assert params["items"][0]["quantity"] == 3 and "id" in params["items"][0]  # same item, more units
    assert limits(owner, org_id)["active_pages"] == before["active_pages"] + 75
    holdings = owner.get(f"/v1/orgs/{org_id}/subscription").json()["addons"]
    assert [(h["code"], h["quantity"]) for h in holdings] == [("page_slots_25", 3)]

    # Removed at the provider (e.g. in the portal): the entitlement ends.
    obj = fake_stripe.retrieve_subscription("sub_test_1")
    obj["items"]["data"] = [i for i in obj["items"]["data"] if i["price"]["id"] != "price_pages"]
    assert deliver(event("customer.subscription.updated", obj)).json()["outcome"] == "synced"
    assert limits(owner, org_id)["active_pages"] == before["active_pages"]
    assert owner.post(path, json={"code": "nope", "quantity": 1}).status_code == 404
    assert owner.post(path, json={"code": "extra_seat", "quantity": 0}).status_code == 422


# ------------------------------------------------------------ tenancy


def test_billing_routes_are_tenant_scoped_and_owner_only(api, fake_stripe):
    owner_a, owner_b = register(), register()
    org_a, org_b = create_org(owner_a, "A", seats=3), create_org(owner_b, "B")
    analyst = add_member(owner_a, org_a, "analyst")
    for path, body in ((f"/v1/orgs/{org_b}/billing/checkout", {}), (f"/v1/orgs/{org_b}/billing/portal", None),
                       (f"/v1/orgs/{org_b}/billing/addons", {"code": "extra_seat", "quantity": 1})):
        assert owner_a.post(path, json=body).status_code == 404  # another tenant's org does not exist
    for path, body in ((f"/v1/orgs/{org_a}/billing/checkout", {}), (f"/v1/orgs/{org_a}/billing/portal", None)):
        assert analyst.post(path, json=body).status_code == 403
    # A provider event for org B never touches org A.
    go_live(fake_stripe, org_b, "agency", sub_id="sub_b")
    assert owner_a.get(f"/v1/orgs/{org_a}/subscription").json()["plan"]["code"] == "starter"
    assert owner_a.post(f"/v1/orgs/{org_a}/billing/portal").json()["code"] == "no_billing_account"
    # An event naming no known subscription or org is ignored.
    stray = sub_obj("sub_unknown", str(uuid.uuid4()), [("price_growth", 1)])
    assert deliver(event("customer.subscription.updated", stray)).json()["outcome"] == "unknown_subscription"


# ------------------------------------------------------------ admin


ADMIN = {"x-admin-token": "test-admin-token"}


def test_admin_margin_render_cost_and_cost_alerts(api, fake_stripe, session, fixture_server, robots, monkeypatch):
    monkeypatch.setattr(api, "admin_token", "test-admin-token")
    owner = register()
    org_id = create_org(owner, "Margin Co")
    go_live(fake_stripe, org_id, "growth")  # $49 / month
    deliver(event("invoice.paid", invoice_obj("in_m", "sub_test_1", org_id, 5390, tax=490)))  # 4,900 + tax
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    now = utcnow()
    check = FetchRun(source_id=src.id, slot_key="20260101T00", status="succeeded", started_at=now,
                     estimated_cost_usd=Decimal("7.00"))
    render = FetchRun(source_id=src.id, slot_key="render:x", status="succeeded", started_at=now,
                      estimated_cost_usd=Decimal("5.00"), browser_ms=12000)
    session.add_all([check, render])
    session.flush()
    session.add_all([CostAllocation(fetch_run_id=check.id, org_id=uuid.UUID(org_id), amount_usd=Decimal("7.00")),
                     CostAllocation(fetch_run_id=render.id, org_id=uuid.UUID(org_id), amount_usd=Decimal("5.00"))])
    session.commit()

    owner_view = owner.get("/v1/admin/console")
    assert owner_view.status_code == 403  # tenant Owner is not platform staff
    body = new_client().get("/v1/admin/console", headers=ADMIN).json()
    org = next(o for o in body["orgs"] if o["org_id"] == org_id)
    assert org["plan_code"] == "growth" and org["revenue_usd"] == "49.00"  # tax excluded
    assert Decimal(org["allocated_usd"]) == Decimal("12") and Decimal(org["render_cost_usd"]) == Decimal("5")
    assert Decimal(org["gross_margin_usd"]) == Decimal("37") and org["gross_margin_pct"] == 75.51
    assert org["monthly_price_usd"] == "49.00" and org["cycle_cost_share"] == 0.2449
    assert org["cost_alert"] is True  # 24.5% > 20%
    assert [a["org_id"] for a in body["cost_alerts"]] == [org_id]
    growth = next(p for p in body["plans"] if p["plan_code"] == "growth")
    assert growth["orgs"] == 1 and growth["revenue_usd"] == "49.00" and growth["gross_margin_pct"] == 75.51
    source = next(s for s in body["sources"] if s["source_id"] == str(src.id))
    assert Decimal(source["render_cost_usd"]) == Decimal("5") and source["render_ratio"] == 0.0
    assert Decimal(body["totals"]["render_cost_usd"]) == Decimal("5")
    assert body["totals"]["revenue_usd"] == "49.00" and body["cost_alert_share_pct"] == 20

    from comi_worker.economics import record_cost_alerts
    with session_scope() as db:
        assert record_cost_alerts(db, utcnow(), 20) == 1
    with session_scope() as db:
        assert record_cost_alerts(db, utcnow(), 20) == 0  # once per org and cycle

    # Pause and resume both need a reason, and both are audited.
    path = f"/v1/admin/sources/{src.id}"
    assert new_client().post(f"{path}/pause", json={}, headers=ADMIN).status_code == 422
    assert new_client().post(f"{path}/pause", json={"reason": "cost spike"}, headers=ADMIN).status_code == 200
    assert new_client().post(f"{path}/resume", json={}, headers=ADMIN).status_code == 422
    assert new_client().post(f"{path}/resume", json={"reason": "rate fixed"}, headers=ADMIN).status_code == 200
    with session_scope() as db:
        reasons = [d["reason"] for d in db.execute(select(AuditLog.details).where(
            AuditLog.action.in_(("source.paused", "source.resumed"))).order_by(AuditLog.created_at)).scalars()]
    assert reasons == ["cost spike", "rate fixed"]


# ------------------------------------------------------ workspace deletion


def _delete_workspace(owner, org_id):
    return owner.client.request("DELETE", f"/v1/orgs/{org_id}", json={"confirm_name": "Acme Intelligence"},
                                headers={"x-csrf-token": owner.csrf})


def test_deleting_a_workspace_closes_its_open_checkout(api, fake_stripe):
    owner = register()
    org_id = create_org(owner)
    assert owner.post(f"/v1/orgs/{org_id}/billing/checkout", json={"plan_code": "growth"}).status_code == 202
    [session_id] = fake_stripe.sessions
    assert _delete_workspace(owner, org_id).status_code == 204
    assert fake_stripe.sessions[session_id]["status"] == "expired"  # nobody can pay for it any more


@pytest.mark.parametrize("target", ["workspace", "account"])
def test_a_checkout_that_was_just_paid_stops_the_deletion(api, fake_stripe, target):
    owner = register()
    org_id = create_org(owner)
    owner.post(f"/v1/orgs/{org_id}/billing/checkout", json={"plan_code": "growth"})
    [session_id] = fake_stripe.sessions
    fake_stripe.pay(session_id, org_id, [("price_growth", 1)])  # the webhook has not arrived yet
    r = _delete_workspace(owner, org_id) if target == "workspace" else owner.client.request(
        "DELETE", "/v1/auth/me", json={"confirm_email": owner.email, "password": PASSWORD},
        headers={"x-csrf-token": owner.csrf})
    assert r.status_code == 409 and r.json()["code"] == "checkout_already_paid"
    sub = owner.get(f"/v1/orgs/{org_id}/subscription").json()  # still there, and paid
    assert sub["billing"]["has_provider_subscription"]
    assert _delete_workspace(owner, org_id).json()["code"] == "subscription_active"
