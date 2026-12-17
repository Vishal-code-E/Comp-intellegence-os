"""Billing pieces that need no database: price map, margins, billing
state, Stripe payload parsing and webhook verification."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import stripe

from comi_core.models import Subscription
from comi_worker.billing import BillingError, PriceEntry, billing_state, parse_price_map, price_for, snapshot_time
from comi_worker.economics import cost_share, gross_margin, minor_to_usd
from comi_worker.stripe_billing import invoice_snapshot, subscription_snapshot, verify

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def test_price_map_parsing():
    entries = parse_price_map(" price_a=plan:growth@1, price_b=addon:extra_seat@2 ,")
    assert entries == [PriceEntry("price_a", "plan", "growth", 1), PriceEntry("price_b", "addon", "extra_seat", 2)]
    assert price_for(entries, "addon", "extra_seat", 2) == "price_b"
    with pytest.raises(BillingError) as exc:
        price_for(entries, "plan", "agency", 1)
    assert exc.value.code == "price_not_configured" and exc.value.status == 503
    assert parse_price_map("") == []
    for bad in ("price_a", "price_a=plan:growth", "price_a=tier:growth@1", "price_a=plan:growth@0",
                "price_a=plan:growth@x", "price_a=plan:growth@1,price_a=plan:business@1"):
        with pytest.raises(ValueError):
            parse_price_map(bad)


def test_gross_margin_in_minor_units():
    m = gross_margin(4900, Decimal("12.00"))
    assert (m.revenue_usd, m.margin_usd, m.margin_pct) == (Decimal("49.00"), Decimal("37.00000000"), 75.51)
    loss = gross_margin(1900, Decimal("25.5"))
    assert loss.margin_usd == Decimal("-6.50000000") and loss.margin_pct == -34.21
    free = gross_margin(0, Decimal("0.3"))
    assert free.margin_pct is None and free.margin_usd == Decimal("-0.30000000")
    assert gross_margin(1, Decimal("0")).margin_pct == 100.0
    assert minor_to_usd(1) == Decimal("0.01") and minor_to_usd(19900) == Decimal("199.00")


def test_cost_share():
    assert cost_share(Decimal("9.80"), 4900) == 0.2
    assert cost_share(Decimal("12"), 4900) == 0.2449
    assert cost_share(Decimal("1"), 0) is None


def _sub(**kw) -> Subscription:
    base = dict(status="active", provider_subscription_id="sub_1", payment_failed_at=None, payment_grace_until=None)
    return Subscription(**{**base, **kw})


def test_billing_state_grace_then_paused():
    assert billing_state(None, NOW).state == "ok"
    assert billing_state(_sub(provider_subscription_id=None, status="trialing"), NOW).state == "ok"
    assert billing_state(_sub(), NOW).state == "ok"
    failed = _sub(status="past_due", payment_failed_at=NOW - timedelta(days=2),
                  payment_grace_until=NOW + timedelta(days=5))
    st = billing_state(failed, NOW)
    assert (st.state, st.reason, st.checks_allowed) == ("grace", "payment_failed", True)
    st = billing_state(failed, NOW + timedelta(days=5))
    assert (st.state, st.reason, st.checks_allowed) == ("paused", "payment_overdue", False)
    assert billing_state(_sub(status="canceled"), NOW).reason == "subscription_canceled"
    assert billing_state(_sub(status="paused"), NOW).reason == "subscription_paused"


def test_snapshot_time_keeps_same_second_events_newer():
    t = datetime(2026, 12, 1, 12, 0, 5, 900000, tzinfo=timezone.utc)
    assert snapshot_time(t) == datetime(2026, 12, 1, 12, 0, 5, tzinfo=timezone.utc)


def test_subscription_snapshot_reads_period_from_items():
    start = int(NOW.timestamp())
    snap = subscription_snapshot({
        "id": "sub_1", "customer": {"id": "cus_1"}, "status": "active", "metadata": {"org_id": "not-a-uuid"},
        "schedule": "sub_sched_1", "cancel_at_period_end": True,
        "items": {"data": [{"id": "si_1", "price": {"id": "price_a"}, "quantity": 1,
                            "current_period_start": start, "current_period_end": start + 86400 * 31}]},
    })
    assert snap.customer_id == "cus_1" and snap.schedule_id == "sub_sched_1" and snap.org_hint is None
    assert snap.period_start == NOW and snap.period_end == NOW + timedelta(days=31)
    assert snap.cancel_at_period_end and [i.price_id for i in snap.items] == ["price_a"]


def test_invoice_snapshot_excludes_tax_and_finds_subscription():
    inv = invoice_snapshot({
        "id": "in_1", "customer": "cus_1", "currency": "eur", "amount_due": 5390, "amount_paid": 5390,
        "total": 5390, "total_excluding_tax": 4900, "created": int(NOW.timestamp()),
        "parent": {"subscription_details": {"subscription": "sub_1", "metadata": {}}},
    }, "paid")
    assert (inv.subscription_id, inv.tax_minor, inv.currency) == ("sub_1", 490, "eur")
    legacy = invoice_snapshot({"id": "in_2", "subscription": "sub_2", "amount_paid": 100, "tax": 10,
                               "created": int(NOW.timestamp())}, "failed")
    assert legacy.subscription_id == "sub_2" and legacy.tax_minor == 10


SECRET = "whsec_unit"


def _signed(payload: str, ts: int | None = None) -> str:
    return stripe.WebhookSignature.generate_signature_header(payload, SECRET, ts)


def test_verify_signature_and_replay_window():
    body = json.dumps({"id": "evt_1", "type": "invoice.paid", "data": {"object": {}}})
    assert verify(body.encode(), _signed(body), SECRET, 300)["id"] == "evt_1"
    old = _signed(body, int(time.time()) - 301)
    cases = [
        (body.encode(), old),                                   # replayed after the window
        ((body + " ").encode(), _signed(body)),                 # body changed
        (body.encode(), _signed(body).replace("v1=", "v1=0")),  # signature changed
        (body.encode(), None),                                  # header missing
        (b"\xff", _signed(body)),                               # not UTF-8
    ]
    for raw, header in cases:
        with pytest.raises(BillingError) as exc:
            verify(raw, header, SECRET, 300)
        assert exc.value.code == "invalid_signature" and exc.value.status == 400
    not_event = json.dumps([1, 2])
    with pytest.raises(BillingError) as exc:
        verify(not_event.encode(), _signed(not_event), SECRET, 300)
    assert exc.value.code == "invalid_event"
