"""Startup guard: with COMI_ENV=production, refuse settings that are only
safe on a developer machine. Every problem is reported at once so a deploy
fails with the full list instead of one item per attempt."""

from __future__ import annotations

from email.utils import parseaddr

from comi_core.settings import Settings


class UnsafeProductionConfig(RuntimeError):
    pass


LIVE_KEY_PREFIXES = ("sk_live_", "rk_live_")


def live_problems(s: Settings) -> list[str]:
    """What still stands between a live Stripe key and real money. Checked in
    every environment, so a live key cannot be used from a laptop."""
    if not s.stripe_secret_key.startswith(LIVE_KEY_PREFIXES):
        if s.stripe_live_payments:
            return ["COMI_STRIPE_LIVE_PAYMENTS is true but COMI_STRIPE_SECRET_KEY is not a live key: "
                    "customers could subscribe with test cards"]
        return []
    out: list[str] = []
    if not s.stripe_live_payments:
        out.append("COMI_STRIPE_SECRET_KEY is a live key; set COMI_STRIPE_LIVE_PAYMENTS=true to take real payments")
    if s.env != "production":
        out.append("a live Stripe key needs COMI_ENV=production")
    if not s.stripe_portal_configuration:
        out.append("COMI_STRIPE_PORTAL_CONFIGURATION must be set with a live key (see scripts/stripe_setup.py)")
    if not s.stripe_tax:
        out.append('COMI_STRIPE_TAX must be "automatic" or "none" with a live key (decide with a tax adviser)')
    if not s.stripe_require_terms:
        out.append("COMI_STRIPE_REQUIRE_TERMS must be true with a live key")
    return out


def sender_problems(s: Settings) -> list[str]:
    """What the chosen email sender still needs, in any environment."""
    name = s.outbox_sender.strip().lower()
    if name in ("", "none", "log"):
        return []
    if name not in ("smtp", "resend"):
        return [f'COMI_OUTBOX_SENDER must be "smtp", "resend", "none" or "log" (is {s.outbox_sender!r})']
    out: list[str] = []
    if "@" not in parseaddr(s.email_from)[1]:
        out.append('COMI_EMAIL_FROM must be the sender, e.g. "compeior <hello@example.com>"')
    if name == "resend" and not s.resend_api_key:
        out.append("COMI_RESEND_API_KEY must be set with COMI_OUTBOX_SENDER=resend")
    if name == "smtp" and not s.smtp_host:
        out.append("COMI_SMTP_HOST must be set with COMI_OUTBOX_SENDER=smtp")
    return out


def problems(s: Settings) -> list[str]:
    if s.env != "production":
        return live_problems(s)
    out: list[str] = []
    if s.allow_private_hosts.strip():
        out.append("COMI_ALLOW_PRIVATE_HOSTS must be empty (it loosens SSRF protection)")
    if s.inline_checks:
        out.append("COMI_INLINE_CHECKS must be false (checks would run inside API requests)")
    if not s.rate_limit_storage.startswith(("redis://", "rediss://", "redis+sentinel://", "redis+cluster://")):
        out.append("COMI_RATE_LIMIT_STORAGE must be Redis (memory:// is per process and resets on restart)")
    if len(s.secret_key) < 32:
        out.append("COMI_SECRET_KEY must be set (32+ characters)")
    if not s.cookie_secure:
        out.append("COMI_COOKIE_SECURE must be true")
    for name, value in (("COMI_APP_BASE_URL", s.app_base_url), ("COMI_PUBLIC_API_URL", s.public_api_url),
                        ("COMI_POST_LOGIN_REDIRECT", s.post_login_redirect)):
        if not value.startswith("https://") or "localhost" in value or "127.0.0.1" in value:
            out.append(f"{name} must be the public https URL (is {value!r})")
    if s.outbox_sender == "log":
        out.append('COMI_OUTBOX_SENDER must not be "log" (messages would be marked sent without delivery); '
                   'use "none" until an email provider is configured')
    out += sender_problems(s)
    if s.outbox_sender in ("smtp", "resend") and "@" not in s.team_email:
        out.append("COMI_TEAM_EMAIL must be set: contact messages and chargeback alerts would reach nobody")
    if s.outbox_sender == "smtp" and s.smtp_security == "none":
        out.append("COMI_SMTP_SECURITY must be starttls or tls (sign-in links would travel unencrypted)")
    if "comi:comi@" in s.database_url:
        out.append("COMI_DATABASE_URL uses the development credentials")
    if s.admin_token and len(s.admin_token) < 32:
        out.append("COMI_ADMIN_TOKEN must be 32+ characters or empty")
    if s.stripe_secret_key:
        secrets = [x.strip() for x in s.stripe_webhook_secret.split(",") if x.strip()]
        if not secrets or not all(x.startswith("whsec_") for x in secrets):
            out.append("COMI_STRIPE_WEBHOOK_SECRET must be set (whsec_...) with COMI_STRIPE_SECRET_KEY: "
                       "payments could not be applied")
        if not s.stripe_prices.strip():
            out.append("COMI_STRIPE_PRICES must be set with COMI_STRIPE_SECRET_KEY (see scripts/stripe_setup.py)")
    out += live_problems(s)
    if s.metrics_token and len(s.metrics_token) < 32:
        out.append("COMI_METRICS_TOKEN must be 32+ characters or empty")
    return out


def enforce(s: Settings) -> None:
    found = problems(s)
    if found:
        raise UnsafeProductionConfig("unsafe configuration:\n- " + "\n- ".join(found))
