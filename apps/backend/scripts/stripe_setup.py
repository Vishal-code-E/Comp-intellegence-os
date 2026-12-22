"""Create compeior's products, prices, Customer Portal settings and webhook
endpoint in a Stripe account, write the matching settings, and check that the
account is ready to take payments.

    python scripts/stripe_setup.py                    # check only, changes nothing
    python scripts/stripe_setup.py --apply --write-env .env
    # real payments (docs/going-live.md):
    python scripts/stripe_setup.py --live --apply --write-env .env.live \\
        --webhook-url https://API-HOST/v1/webhooks/billing
    python scripts/stripe_setup.py --live             # exits 1 while something is missing

The key is read from COMI_STRIPE_SECRET_KEY (environment or .env); a live key
needs --live. Prices come from the plans and add-ons in the database, so
the amount charged is the amount shown in the app. Safe to run again: prices
are found by lookup key, and one whose amount, currency or interval differs
stops the script. Secrets are never printed. No customer is ever charged.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import stripe
from sqlalchemy import func, select

from comi_core.db import session_scope
from comi_core.models import Addon, Plan
from comi_core.production import LIVE_KEY_PREFIXES
from comi_core.settings import Settings, get_settings
from comi_worker.stripe_billing import HANDLED_EVENTS, TEST_KEY_PREFIXES, checkout_rules

PORTAL_TAG = "compeior-portal-v1"
WEBHOOK_PATH = "/v1/webhooks/billing"
# Stripe's product tax code "Software as a service (SaaS) - business use".
SAAS_TAX_CODE = "txcd_10103001"
LEGAL_PAGES = ("/terms", "/privacy", "/refunds")
# In the HTML of a legal page whose company details are not filled in
# (apps/frontend/src/components/marketing/legal-page.tsx).
DRAFT_MARK = "data-legal-draft"
PORTAL_FEATURES = {
    "customer_update": {"enabled": True, "allowed_updates": ["address", "email", "name", "tax_id"]},
    "invoice_history": {"enabled": True},
    "payment_method_update": {"enabled": True},
    "subscription_cancel": {"enabled": True, "mode": "at_period_end"},
    # Downgrades go through the app, where people choose what to keep.
    "subscription_update": {"enabled": False},
}


def catalog() -> list[tuple[str, str, int, str, int, str]]:
    """(kind, code, version, name, amount, currency), latest versions."""
    out = []
    with session_scope() as db:
        for kind, model in (("plan", Plan), ("addon", Addon)):
            newest = select(model.code, func.max(model.version).label("v")).group_by(model.code).subquery()
            rows = db.execute(select(model).join(newest, (model.code == newest.c.code) & (model.version == newest.c.v))
                              .order_by(model.price_minor)).scalars()
            out += [(kind, r.code, r.version, r.name, r.price_minor, r.currency.lower()) for r in rows]
    return out


def mismatch(price: dict, amount: int, currency: str) -> str | None:
    recurring = price.get("recurring") or {}
    wrong = [f"{name} is {have!r}, expected {want!r}" for name, have, want in (
        ("amount", price.get("unit_amount"), amount), ("currency", price.get("currency"), currency),
        ("interval", (recurring.get("interval"), recurring.get("interval_count")), ("month", 1)),
        ("usage type", recurring.get("usage_type"), "licensed"), ("active", price.get("active"), True),
    ) if have != want]
    return "; ".join(wrong) or None


def ensure_prices(api, apply: bool, tax: bool = False) -> tuple[list[str], bool]:
    """COMI_STRIPE_PRICES entries, and whether all of them exist."""
    entries, complete = [], True
    for kind, code, version, name, amount, currency in catalog():
        target = f"{kind}:{code}@{version}"
        lookup = f"compeior_{kind}_{code}_v{version}"
        found = api.prices.list({"lookup_keys": [lookup], "limit": 1}).to_dict()["data"]
        if found:
            wrong = mismatch(found[0], amount, currency)
            if wrong:
                sys.exit(f"{target}: price {found[0]['id']} does not match the plan in the app: {wrong}")
            price_id, note = found[0]["id"], "ok"
            if tax and found[0].get("tax_behavior") != "exclusive":
                # The app shows prices before tax. Stripe lets this be set once.
                if found[0].get("tax_behavior") == "inclusive":
                    sys.exit(f"{target}: price {price_id} includes tax, but the app shows prices before tax")
                if apply:
                    api.prices.update(price_id, {"tax_behavior": "exclusive"})
                else:
                    note, complete = "tax behavior not set", False
        elif apply:
            price_id, note = api.prices.create({
                "currency": currency, "unit_amount": amount, "recurring": {"interval": "month"}, "lookup_key": lookup,
                "tax_behavior": "exclusive",
                "product_data": {"name": f"compeior {name}", "tax_code": SAAS_TAX_CODE,
                                 "metadata": {"compeior": target}},
                "metadata": {"compeior": target},
            }, {"idempotency_key": f"setup:{lookup}:{amount}:{currency}"}).id, "created"
        else:
            price_id, note, complete = None, "missing", False
        print(f"  {target:<24} {amount / 100:>8.2f} {currency.upper()}/month  {note}")
        if price_id:
            entries.append(f"{price_id}={target}")
    return entries, complete


def ensure_portal(api, apply: bool, site: str = "") -> str | None:
    settings: dict = {"features": PORTAL_FEATURES}
    if site.startswith("https://"):
        settings["business_profile"] = {"terms_of_service_url": f"{site}/terms", "privacy_policy_url": f"{site}/privacy"}
    for conf in api.billing_portal.configurations.list({"limit": 100, "active": True}).to_dict()["data"]:
        if (conf.get("metadata") or {}).get("compeior") == PORTAL_TAG:
            if apply:
                api.billing_portal.configurations.update(conf["id"], settings)
            print("  customer portal          ok")
            return conf["id"]
    if not apply:
        print("  customer portal          missing")
        return None
    conf = api.billing_portal.configurations.create({**settings, "metadata": {"compeior": PORTAL_TAG}})
    print("  customer portal          created")
    return conf.id


def ensure_webhook(api, url: str, apply: bool) -> tuple[bool, str | None]:
    """Whether the endpoint exists with every event we handle, and its signing
    secret, which Stripe only gives at the moment it is created."""
    for ep in api.webhook_endpoints.list({"limit": 100}).to_dict()["data"]:
        if ep["url"] != url:
            continue
        missing = set() if "*" in ep["enabled_events"] else set(HANDLED_EVENTS) - set(ep["enabled_events"])
        if (missing or ep["status"] != "enabled") and not apply:
            print(f"  webhook endpoint         {'missing events' if missing else 'disabled'}")
            return False, None
        if missing or ep["status"] != "enabled":
            api.webhook_endpoints.update(ep["id"], {
                "enabled_events": sorted(set(ep["enabled_events"]) | set(HANDLED_EVENTS)), "disabled": False})
        print("  webhook endpoint         ok")
        return True, None
    if not apply:
        print("  webhook endpoint         missing")
        return False, None
    ep = api.webhook_endpoints.create({"url": url, "enabled_events": list(HANDLED_EVENTS),
                                       "api_version": stripe.api_version, "description": "compeior billing"})
    print("  webhook endpoint         created")
    return True, ep.secret


# ------------------------------------------------------------ ready to sell?


def account_findings(account: dict) -> list[str]:
    out = []
    if not account.get("details_submitted"):
        out.append("the Stripe account isn't activated: finish the business details in the dashboard")
    if not account.get("charges_enabled"):
        out.append("Stripe doesn't let this account charge cards yet (charges_enabled is off)")
    if not account.get("payouts_enabled"):
        out.append("payouts to your bank are off: add or verify the bank account")
    profile = account.get("business_profile") or {}
    if not (profile.get("support_email") or profile.get("support_url")):
        out.append("no support contact in Stripe's public details: buyers who can't reach you dispute the charge")
    if not (((account.get("settings") or {}).get("card_payments") or {}).get("statement_descriptor_prefix")
            or ((account.get("settings") or {}).get("payments") or {}).get("statement_descriptor")):
        out.append("no statement descriptor: people dispute charges they don't recognize")
    return out


def tax_findings(api) -> list[str]:
    out = []
    if api.tax.settings.retrieve().to_dict().get("status") != "active":
        out.append("Stripe Tax isn't active: set the origin address and default tax code")
    if not api.tax.registrations.list({"status": "active", "limit": 1}).to_dict()["data"]:
        out.append("Stripe Tax has no active registration, so it would add no tax anywhere")
    return out


def legal_findings(site: str) -> list[str]:
    if not site.startswith("https://"):
        return [f"COMI_APP_BASE_URL must be the public https site (is {site!r})"]
    out = []
    for path in LEGAL_PAGES:
        try:
            with urllib.request.urlopen(f"{site}{path}", timeout=10) as r:  # noqa: S310 - https, checked above
                if DRAFT_MARK in r.read(2_000_000).decode("utf-8", "replace"):
                    out.append(f"{site}{path} is still a draft: set the NEXT_PUBLIC_LEGAL_* values and redeploy the site")
        except (urllib.error.URLError, TimeoutError) as exc:
            out.append(f"{site}{path} doesn't load ({getattr(exc, 'code', None) or type(exc).__name__})")
    return out


def try_checkout(api, settings: Settings, price_id: str) -> list[str]:
    """Open a Checkout page with the app's own parameters and close it at once.
    Finds what only shows when somebody tries to pay, such as no terms URL."""
    site = settings.app_base_url.rstrip("/")
    try:
        page = api.checkout.sessions.create({
            "mode": "subscription", "line_items": [{"price": price_id, "quantity": 1}],
            "success_url": f"{site}/", "cancel_url": f"{site}/", "expires_at": int(time.time()) + 35 * 60,
            "metadata": {"compeior": "setup-check"}, **checkout_rules(settings)})
        api.checkout.sessions.expire(page.id)
    except stripe.StripeError as exc:
        return [f"a checkout page can't be opened: {exc.user_message or exc.code or type(exc).__name__}"]
    return []


def attempt(what: str, check) -> list[str]:
    """A check the key may not be allowed to make is reported, not skipped."""
    try:
        return check()
    except stripe.PermissionError:
        return [f"{what}: this restricted key can't read it; check it in the dashboard or use a key that can"]
    except stripe.StripeError as exc:
        return [f"{what}: Stripe answered with an error ({type(exc).__name__}); run the check again"]


def write_env(path: Path, values: dict[str, str]) -> None:
    """Set the values in an env file, leaving every other line as it is."""
    text = path.read_text() if path.exists() else ""
    for name, value in values.items():
        line = f"{name}={value}"
        pattern = re.compile(rf"^{name}=.*$", re.M)
        if pattern.search(text):
            text = pattern.sub(lambda _m, line=line: line, text)
        else:
            text = text + ("" if not text or text.endswith("\n") else "\n") + line + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env-")  # mode 0600; replaced in one step
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--apply", action="store_true", help="create missing prices and portal settings")
    args.add_argument("--live", action="store_true", help="work on the live account: real prices, real payments")
    args.add_argument("--webhook-url", metavar="URL", help=f"create or check the endpoint https://API-HOST{WEBHOOK_PATH}")
    args.add_argument("--write-env", type=Path, metavar="FILE",
                      help="set the prices, portal ID and a new webhook secret in FILE")
    opts = args.parse_args()
    settings = get_settings()
    key, mode = settings.stripe_secret_key, "live" if opts.live else "test"
    if not key:
        sys.exit(f"set COMI_STRIPE_SECRET_KEY to a {mode}-mode key (sk_{mode}_... or rk_{mode}_...) first")
    if not key.startswith(LIVE_KEY_PREFIXES if opts.live else TEST_KEY_PREFIXES):
        sys.exit(f"COMI_STRIPE_SECRET_KEY is not a {mode}-mode key" + ("" if opts.live else "; a live key needs --live"))
    if opts.webhook_url:
        parts = urlsplit(opts.webhook_url)
        if parts.scheme != "https" or parts.path != WEBHOOK_PATH or parts.query or parts.username:
            sys.exit(f"--webhook-url must look like https://API-HOST{WEBHOOK_PATH}")
        if opts.apply and not opts.write_env:
            sys.exit("--webhook-url with --apply needs --write-env: Stripe shows the signing secret only once")
    api = stripe.StripeClient(key, max_network_retries=2).v1
    site, tax = settings.app_base_url.rstrip("/"), settings.stripe_tax == "automatic"
    print(f"Stripe {mode} account" + (":" if opts.apply else " (check only, nothing is changed):"))
    webhook, secret = True, None
    try:
        entries, complete = ensure_prices(api, opts.apply, tax)
        portal = ensure_portal(api, opts.apply, site)
        if opts.webhook_url:
            webhook, secret = ensure_webhook(api, opts.webhook_url, opts.apply)
    except stripe.AuthenticationError:
        sys.exit(f"Stripe refused the key: copy it again from the dashboard ({mode} mode)")
    except stripe.StripeError as exc:
        sys.exit(f"Stripe answered with an error: {type(exc).__name__}: {exc.user_message or exc.code}")
    values = {"COMI_STRIPE_PRICES": ",".join(entries)} if complete else {}
    if portal:
        values["COMI_STRIPE_PORTAL_CONFIGURATION"] = portal
    if secret:
        values["COMI_STRIPE_WEBHOOK_SECRET"] = secret
    if opts.write_env and values:
        write_env(opts.write_env, values)  # before anything else can fail: the secret can't be read again
        print(f"\nWrote {', '.join(values)} to {opts.write_env}.")
    elif values:
        print("\n" + "\n".join(f"{k}={v}" for k, v in values.items()))
    if not complete or portal is None or not webhook:
        sys.exit("\nRun again with --apply to create what is missing.")
    if opts.webhook_url and not secret:
        print("The endpoint already existed; its signing secret is in the Stripe dashboard.")
    if not opts.webhook_url:
        print(f"\nWebhook events to send to POST {WEBHOOK_PATH}:\n  " + ",".join(HANDLED_EVENTS))

    findings = attempt("account", lambda: account_findings(api.accounts.retrieve_current().to_dict()))
    if tax:
        findings += attempt("tax", lambda: tax_findings(api))
    if opts.live:
        findings += legal_findings(site)
        if settings.stripe_tax == "":
            findings.append('COMI_STRIPE_TAX is not chosen ("automatic" or "none")')
        if not settings.stripe_require_terms:
            findings.append("COMI_STRIPE_REQUIRE_TERMS is not true")
    if opts.apply:
        findings += try_checkout(api, settings, entries[0].split("=")[0])
    if findings:
        print("\nBefore taking real payments:\n- " + "\n- ".join(findings))
        if opts.live:
            sys.exit(1)
    else:
        print("\nThe account is ready to take payments.")


if __name__ == "__main__":
    main()
