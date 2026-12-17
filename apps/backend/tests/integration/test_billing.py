"""Stripe billing (test mode): checkout, webhooks, payment grace, upgrades,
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
    AuditLog, BillingCheckout, BillingEvent, CostAllocation, FetchRun, PlanChange, Subscription, utcnow,
)
from comi_worker import billing as domain
from comi_worker.pipeline import register_source
from comi_worker.scheduler import plan_due
from comi_worker.stripe_billing import StripeGateway, build_gateway

from .api_helpers import add_member, create_org, new_client, register

SECRET = "whsec_test_comi"
PRICES = ("price_starter=plan:starter@1,price_growth=plan:growth@1,price_business=plan:business@1,"
          "price_agency=plan:agency@1,price_seat=addon:extra_seat@1,price_pages=addon:page_slots_25@1,"
          "price_checks=addon:checks_1000@1")
DAY = 86400


class FakeStripe:
    """In-memory stand-in for the Stripe API calls the gateway makes."""

    def __init__(self) -> None:
        self.subs: dict[str, dict] = {}
        self.calls: list[tuple[str, object]] = []
        self.require_action = False
        self.n = 0

    def _next(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}_{self.n}"

    def create_checkout_session(self, params, idempotency_key):
        self.calls.append(("checkout", {**params, "_key": idempotency_key}))
        sid = self._next("cs_test")
        return {"id": sid, "url": f"https://checkout.stripe.test/{sid}"}

    def create_portal_session(self, params):
        self.calls.append(("portal", params))
        return {"url": "https://billing.stripe.test/session"}

    def retrieve_subscription(self, subscription_id):
        return copy.deepcopy(self.subs[subscription_id])

    def update_subscription(self, subscription_id, params, idempotency_key):
        self.calls.append(("update", params))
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


def test_live_keys_are_refused(api):
    with pytest.raises(RuntimeError, match="test-mode"):
        build_gateway(api.model_copy(update={"stripe_secret_key": "sk_live_abc"}))
    live = event("invoice.paid", {"id": "in_live"})
    live["livemode"] = True
    gateway = build_gateway(api.model_copy(update={"stripe_secret_key": "sk_test_x", "stripe_webhook_secret": SECRET,
                                                   "stripe_prices": PRICES}), api=FakeStripe())
    app.dependency_overrides[get_billing] = lambda: gateway
    assert deliver(live).json()["outcome"] == "live_mode_event"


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
    assert "card" not in json.dumps(params)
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
