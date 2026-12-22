"""Billing pieces that need no database: price map, margins, billing
state, Stripe payload parsing and webhook verification."""

from __future__ import annotations

import importlib.util
import io
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus

import pytest
import stripe

from comi_core.models import Subscription
from comi_core.settings import Settings
from comi_worker.billing import BillingError, PriceEntry, billing_state, parse_price_map, price_for, snapshot_time
from comi_worker.economics import cost_share, gross_margin, minor_to_usd
from comi_worker.stripe_billing import SdkStripeApi, _provider_errors, invoice_snapshot, subscription_snapshot, verify

_spec = importlib.util.spec_from_file_location(
    "stripe_setup", Path(__file__).resolve().parents[2] / "scripts" / "stripe_setup.py")
stripe_setup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stripe_setup)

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


def test_verify_accepts_either_secret_during_rotation():
    body = json.dumps({"id": "evt_1", "type": "invoice.paid", "data": {"object": {}}})
    assert verify(body.encode(), _signed(body), f"whsec_new, {SECRET}", 300)["id"] == "evt_1"
    with pytest.raises(BillingError):
        verify(body.encode(), _signed(body), "whsec_new,whsec_other", 300)


@pytest.mark.parametrize("error, code, status", [
    (stripe.CardError("Your card was declined.", None, "card_declined"), "card_declined", 402),
    (stripe.IdempotencyError("keys"), "change_already_submitted", 409),
    (stripe.RateLimitError("slow down"), "billing_provider_unavailable", 503),
    (stripe.APIConnectionError("no route"), "billing_provider_unavailable", 503),
    (stripe.AuthenticationError("Invalid API Key provided: sk_test_abc"), "billing_provider_error", 502),
    (stripe.InvalidRequestError("No such session", "id", code="resource_missing"), "provider_object_missing", 502),
    (stripe.InvalidRequestError("No such price: 'price_x'", "items"), "billing_provider_error", 502),
])
def test_provider_errors_are_mapped_without_leaking_details(error, code, status, caplog):
    @_provider_errors
    def call():
        raise error

    with pytest.raises(BillingError) as exc:
        call()
    assert (exc.value.code, exc.value.status) == (code, status)
    shown = f"{exc.value.message} {exc.value.details} {caplog.text}"
    assert "sk_test_abc" not in shown and "price_x" not in shown


def test_disputed_subscription_is_paused_without_grace():
    st = billing_state(_sub(disputed_at=NOW), NOW)
    assert (st.state, st.reason) == ("paused", "payment_disputed")


def test_setup_script_refuses_a_price_that_differs_and_keeps_env_lines(tmp_path):
    price = {"unit_amount": 4900, "currency": "usd", "active": True,
             "recurring": {"interval": "month", "interval_count": 1, "usage_type": "licensed"}}
    assert stripe_setup.mismatch(price, 4900, "usd") is None
    assert "amount" in stripe_setup.mismatch({**price, "unit_amount": 49}, 4900, "usd")
    assert "interval" in stripe_setup.mismatch(
        {**price, "recurring": {**price["recurring"], "interval": "year"}}, 4900, "usd")
    env = tmp_path / ".env"
    env.write_text("# keep\nCOMI_STRIPE_PRICES=\nOTHER=a=b\n")
    stripe_setup.write_env(env, {"COMI_STRIPE_PRICES": "price_1=plan:growth@1", "NEW": "x"})
    assert env.read_text() == "# keep\nCOMI_STRIPE_PRICES=price_1=plan:growth@1\nOTHER=a=b\nNEW=x\n"
    assert env.stat().st_mode & 0o077 == 0


def test_sdk_calls_reach_the_right_endpoints():
    """The real SDK against a local server: paths, parameters and parsing."""
    seen: list[tuple[str, str, str, str | None]] = []
    replies = {
        "/v1/invoice_payments": {"object": "list", "url": "/v1/invoice_payments", "has_more": False,
                                 "data": [{"id": "inpay_1", "object": "invoice_payment", "invoice": "in_1"}]},
        "/v1/checkout/sessions": {"id": "cs_1", "object": "checkout.session", "url": "https://checkout.stripe.com/x"},
        "/v1/checkout/sessions/cs_1": {"id": "cs_1", "object": "checkout.session", "status": "complete"},
        "/v1/checkout/sessions/cs_1/expire": {"id": "cs_1", "object": "checkout.session", "status": "expired"},
        "/v1/subscriptions/sub_1": {"id": "sub_1", "object": "subscription", "status": "active"},
    }

    class Handler(BaseHTTPRequestHandler):
        def reply(self):
            path, _, query = self.path.partition("?")
            body = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
            seen.append((self.command, path, unquote_plus(query or body), self.headers.get("idempotency-key")))
            data = json.dumps(replies[path]).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = reply

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        api = SdkStripeApi("sk_test_x")
        api._v1 = stripe.StripeClient(
            "sk_test_x", base_addresses={"api": f"http://127.0.0.1:{server.server_port}"}, max_network_retries=0).v1
        assert api.invoice_for_payment("pi_1") == "in_1"
        assert api.retrieve_checkout_session("cs_1")["status"] == "complete"
        assert api.expire_checkout_session("cs_1")["status"] == "expired"
        assert api.retrieve_subscription("sub_1")["id"] == "sub_1"
        created = api.create_checkout_session({
            "mode": "subscription", "allowed_payment_method_types": ["card"], "adaptive_pricing": {"enabled": False},
            "line_items": [{"price": "price_1", "quantity": 2}]}, "key-1")
        assert created["url"].startswith("https://checkout.stripe.com/")
    finally:
        server.shutdown()
        server.server_close()
    assert [(m, p) for m, p, _, _ in seen] == [
        ("GET", "/v1/invoice_payments"), ("GET", "/v1/checkout/sessions/cs_1"),
        ("POST", "/v1/checkout/sessions/cs_1/expire"), ("GET", "/v1/subscriptions/sub_1"),
        ("POST", "/v1/checkout/sessions")]
    assert "payment[type]=payment_intent" in seen[0][2] and "payment[payment_intent]=pi_1" in seen[0][2]
    assert "expand[0]=latest_invoice" in seen[3][2]
    assert "line_items[0][quantity]=2" in seen[4][2] and "adaptive_pricing[enabled]=false" in seen[4][2]
    assert seen[4][3] == "key-1"


# ------------------------------------------------------------ setup script


class StripeStandIn:
    """Answers the setup script's calls over HTTP and remembers what it made."""

    def __init__(self, account: dict, terms_url: bool = True) -> None:
        self.made: dict[str, dict] = {}
        self.posts: list[tuple[str, dict]] = []
        self.account, self.terms_url = account, terms_url
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                stand_in.answer(self, "GET", None)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
                stand_in.answer(self, "POST", {k: v[0] for k, v in parse_qs(body).items()})

            def log_message(self, *_args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, h, method: str, form: dict | None) -> None:
        path, _, query = h.path.partition("?")
        status, reply = 200, {"object": "list", "url": path, "has_more": False, "data": []}
        if method == "POST":
            self.posts.append((path, form))
            obj_id = f"new_{path.rsplit('/', 1)[-1]}_{len(self.posts)}"
            reply = {"id": obj_id, "object": "x", "status": "enabled"}
            if path == "/v1/webhook_endpoints":
                reply |= {"url": form["url"], "secret": "whsec_from_stripe",
                          "enabled_events": [v for k, v in form.items() if k.startswith("enabled_events")]}
            if path == "/v1/prices":
                reply |= {"unit_amount": int(form["unit_amount"]), "currency": form["currency"], "active": True,
                          "tax_behavior": form["tax_behavior"],
                          "recurring": {"interval": "month", "interval_count": 1, "usage_type": "licensed"}}
                path += "?" + form["lookup_key"]
            if path == "/v1/billing_portal/configurations":
                reply |= {"metadata": {"compeior": form["metadata[compeior]"]}}
            if path == "/v1/checkout/sessions" and not self.terms_url:
                status, reply = 400, {"error": {"type": "invalid_request_error", "message": "set a terms of service URL"}}
            self.made[path] = reply
        elif path == "/v1/account":
            reply = {"id": "acct_1", "object": "account", **self.account}
        elif path == "/v1/tax/settings":
            reply = {"object": "tax.settings", "status": "active"}
        elif path == "/v1/tax/registrations":
            reply["data"] = [{"id": "taxreg_1", "object": "tax.registration"}]
        elif path == "/v1/prices":
            found = self.made.get("/v1/prices?" + parse_qs(query)["lookup_keys[0]"][0])
            reply["data"] = [found] if found else []
        elif path in self.made:
            reply["data"] = [self.made[path]]
        data = json.dumps(reply).encode()
        h.send_response(status)
        h.send_header("content-type", "application/json")
        h.send_header("content-length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)


READY_ACCOUNT = {"details_submitted": True, "charges_enabled": True, "payouts_enabled": True,
                 "business_profile": {"support_email": "help@compeior.example"},
                 "settings": {"payments": {"statement_descriptor": "COMPEIOR"}}}
HOOK = "https://api.compeior.example/v1/webhooks/billing"


@pytest.fixture
def run_setup(monkeypatch, capsys):
    """Run the script as from a shell; returns (exit code or message, output)."""
    servers = []

    def start(stand_in: StripeStandIn, *args: str, page: str = "<html>Terms</html>", **settings):
        servers.append(stand_in.server)
        real = stripe.StripeClient
        monkeypatch.setattr(stripe_setup.stripe, "StripeClient", lambda key, **_kw: real(
            key, base_addresses={"api": f"http://127.0.0.1:{stand_in.server.server_port}"}, max_network_retries=0))
        values = {"stripe_secret_key": "sk_live_secret", "stripe_tax": "automatic", "stripe_require_terms": True,
                  "app_base_url": "https://compeior.example", **settings}
        monkeypatch.setattr(stripe_setup, "get_settings", lambda: Settings(**values))
        monkeypatch.setattr(stripe_setup, "catalog", lambda: [("plan", "growth", 1, "Growth", 4900, "usd")])
        monkeypatch.setattr(stripe_setup.urllib.request, "urlopen", lambda *_a, **_k: io.BytesIO(page.encode()))
        monkeypatch.setattr("sys.argv", ["stripe_setup.py", *args])
        try:
            stripe_setup.main()
            code = 0
        except SystemExit as exc:
            code = exc.code
        finally:
            monkeypatch.setattr(stripe_setup.stripe, "StripeClient", real)
        return code, capsys.readouterr().out

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_live_setup_creates_everything_once_and_keeps_the_secret_off_screen(run_setup, tmp_path):
    account, env = StripeStandIn(READY_ACCOUNT), tmp_path / ".env.live"
    args = ("--live", "--apply", "--webhook-url", HOOK, "--write-env", str(env))
    code, out = run_setup(account, *args)
    assert code == 0 and "ready to take payments" in out, out
    assert "whsec_from_stripe" not in out and "sk_live_secret" not in out
    written = env.read_text()
    assert "=plan:growth@1" in written and "COMI_STRIPE_WEBHOOK_SECRET=whsec_from_stripe" in written
    assert env.stat().st_mode & 0o077 == 0  # nobody else on the machine can read it
    posts = dict(account.posts)
    assert posts["/v1/prices"]["tax_behavior"] == "exclusive" and posts["/v1/prices"]["unit_amount"] == "4900"
    assert posts["/v1/checkout/sessions"]["consent_collection[terms_of_service]"] == "required"
    assert account.posts[-1][0].endswith("/expire")  # the trial page is closed again

    before = env.read_text()
    assert run_setup(account, *args)[0] == 0
    paths = [p for p, _ in account.posts]
    assert paths.count("/v1/prices") == paths.count("/v1/webhook_endpoints") == 1
    assert env.read_text() == before  # the secret from the first run stays


def test_live_check_names_what_is_missing_and_changes_nothing(run_setup):
    account = StripeStandIn({**READY_ACCOUNT, "charges_enabled": False, "business_profile": {}})
    code, out = run_setup(account, "--live")
    assert "--apply" in code and account.posts == []
    code, out = run_setup(account, "--live", "--apply", page="<p data-legal-draft>", stripe_tax="", stripe_require_terms=False)
    assert code == 1
    for text in ("charges_enabled", "no support contact", "/terms is still a draft", "COMI_STRIPE_TAX", "REQUIRE_TERMS"):
        assert text in out, text


def test_setup_reports_a_checkout_page_that_cannot_open(run_setup):
    code, out = run_setup(StripeStandIn(READY_ACCOUNT, terms_url=False), "--live", "--apply")
    assert code == 1 and "set a terms of service URL" in out


@pytest.mark.parametrize("args,settings,message", [
    ((), {}, "needs --live"),
    (("--live",), {"stripe_secret_key": "sk_test_x"}, "not a live-mode key"),
    (("--live", "--webhook-url", "http://api.example/v1/webhooks/billing"), {}, "must look like"),
    (("--live", "--apply", "--webhook-url", HOOK), {}, "only once"),
])
def test_setup_refuses_a_risky_call(run_setup, args, settings, message):
    account = StripeStandIn(READY_ACCOUNT)
    code, _out = run_setup(account, *args, **settings)
    assert message in code and account.posts == []
