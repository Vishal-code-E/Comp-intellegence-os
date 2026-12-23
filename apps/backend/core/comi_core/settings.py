from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="COMI_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://comi:comi@localhost:5432/comi"
    # "development" (default) or "production". Production refuses to start
    # with settings that are only safe on a laptop (see comi_core.production).
    env: str = "development"
    # Database pool per process and a server-side statement timeout (ms, 0 = off).
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout_s: int = 10
    db_pool_recycle_s: int = 1800
    db_statement_timeout_ms: int = 30_000
    # Number of trusted reverse proxies in front of the API (Vercel rewrite,
    # load balancer). With N > 0 the client IP is the Nth address from the
    # right of X-Forwarded-For; 0 trusts no header and uses the socket peer.
    trusted_proxy_hops: int = 0
    # Emit one JSON object per log line (with request IDs) instead of text.
    log_json: bool = False
    # Error tracking (Sentry or a compatible server). Empty: off.
    sentry_dsn: str = ""
    # Version shown on reported errors, e.g. the git commit being deployed.
    release: str = ""
    # Bearer token for GET /metrics (Prometheus format). Empty: the endpoint
    # answers 404 and nothing is collected.
    metrics_token: str = ""
    # Errors reported by the web app: per client, and in total so a bad
    # release or abuse cannot flood the logs or the error tracker's quota.
    client_error_rate_per_ip: str = "10/minute"
    client_error_rate_total: str = "300/hour"
    redis_url: str = "redis://localhost:6379/0"
    user_agent: str = "ComiResearchBot/0.1 (+https://example.invalid/bot)"
    evidence_dir: str = "./evidence"

    # Fetch bounds (Section 09: resource isolation)
    connect_timeout_s: float = 5.0
    read_timeout_s: float = 15.0
    max_response_bytes: int = 3_000_000
    max_redirects: int = 5
    max_retries: int = 2
    renderer_socket: str = ""
    # Politeness: outbound requests per competitor host, shared by the API
    # (analyze, discovery) and every worker through rate_limit_storage.
    # Empty disables the limit.
    host_fetch_rate: str = "30/minute"
    # Paste-and-analyze results for links and names are cached (public page
    # data, shared across organizations) for this many seconds; 0 disables.
    analyze_cache_ttl_s: int = 900
    # Email delivery: "smtp" (any provider) or "resend" (over HTTPS, for hosts
    # that block SMTP). "log" logs and marks messages sent (development only);
    # "none" keeps them pending until a provider is configured.
    outbox_sender: str = "log"
    outbox_max_attempts: int = 8
    # Sender of every email, e.g. "compeior <hello@example.com>". The domain
    # needs the provider's SPF and DKIM records.
    email_from: str = ""
    email_reply_to: str = ""
    # Where contact messages, cost alerts and chargebacks go. Empty: they
    # wait in the outbox.
    team_email: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    # "starttls" (port 587), "tls" (port 465) or "none" (local test servers).
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    resend_api_key: str = ""
    # Retention (days) for rows nothing reads after they expire or complete.
    retention_sessions_days: int = 30
    retention_idempotency_days: int = 2
    retention_outbox_sent_days: int = 30
    retention_discovery_jobs_days: int = 30
    # Webhook bodies hold billing names and emails; the event row is kept.
    retention_billing_payload_days: int = 90
    retention_notifications_read_days: int = 90

    # Comma separated hostnames that may resolve to private IPs.
    # For the deterministic fixture server only; must be empty in production.
    allow_private_hosts: str = ""

    # Number of consecutive observations needed to confirm a material change.
    confirmations_required: int = 2

    # Shared secret for research/admin routes until DEV-01 auth exists.
    # Empty disables those routes.
    admin_token: str = ""
    # Run manual research checks inside the API process (dev/tests only).
    inline_checks: bool = False

    # Versioned rate card used for estimated resource cost.
    rate_card_version: str = "2026-12-draft"

    # ---------------------------------------------------- auth (DEV-01)
    # Signs short-lived OIDC flow cookies and email verification tokens.
    # Required for auth routes; generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
    secret_key: str = ""
    # Public base URL of this API, used to build OIDC redirect URIs.
    public_api_url: str = "http://localhost:8000"
    # Where the browser lands after a successful SSO sign-in.
    post_login_redirect: str = "http://localhost:3000/"
    cookie_secure: bool = True
    session_ttl_hours: int = 24 * 14
    invite_ttl_hours: int = 24 * 7
    email_verify_ttl_hours: int = 48
    # Password reset links work once, for this long.
    password_reset_ttl_minutes: int = 60
    password_reset_rate_per_ip: str = "10/hour"
    password_reset_rate_per_email: str = "3/hour"
    # Personal data downloads, per user.
    account_export_rate_per_user: str = "10/hour"
    # argon2id cost (defaults are argon2-cffi's RFC 9106 "low memory" profile).
    argon2_time_cost: int = 3
    argon2_memory_kib: int = 65536
    # Rate limits ("limits" notation) and their storage (memory:// or redis://...).
    rate_limit_storage: str = "memory://"
    login_rate_per_ip: str = "20/minute"
    login_rate_per_email: str = "10/15minutes"
    sso_rate_per_ip: str = "30/minute"
    manual_check_rate_per_watch: str = "6/hour"
    # Each discovery crawls up to 28 requests and is charged to the organization.
    discovery_rate_per_org: str = "10/hour"
    # Public contact form: messages go to team_email.
    contact_rate_per_ip: str = "5/hour"
    # Paste-and-analyze: link and name inputs fetch up to 12 requests each; pasted text is free.
    analyze_rate_per_org: str = "30/hour"
    # Optional assistant on the Analyze page (Claude). Empty key: the assistant is
    # off and the page works as the deterministic analyzer only. Each message
    # makes one or more billed model calls; the limit is per organization.
    anthropic_api_key: str = ""
    assistant_model: str = "claude-opus-5-5"
    assistant_effort: str = "medium"
    assistant_rate_per_org: str = "60/hour"
    # Plan code (latest version) given to new organizations until billing exists.
    default_plan_code: str = "starter"
    trial_days: int = 30
    # Pause new checks when a trial ends without a subscription. While there is
    # no way to pay (a free beta), false keeps trials rolling over instead.
    trial_expiry_enabled: bool = True
    # Email owners this many days before the trial ends (0 = no reminder).
    trial_reminder_days: int = 3
    # Weekly brief emails go out from this UTC hour every Monday.
    weekly_brief_hour_utc: int = 8

    # ------------------------------------------- plans and quotas (Step 2)
    # Quota alert thresholds (percent of logical checks per cycle).
    usage_alert_thresholds: str = "70,90,100"
    # Members suspended by a downgrade keep read access for this long.
    downgrade_grace_days: int = 14
    # Default per-source cost guardrail, US cents per UTC day.
    source_daily_cost_cap_minor: int = 50
    # Release quota reservations left "reserved" for longer than this.
    stuck_reservation_minutes: int = 60

    # ------------------------------------------------------ billing (Stripe)
    # A test-mode key, or a live one (sk_live_/rk_live_), which takes real money
    # and is refused at startup unless everything in production.live_problems
    # is in place, starting with the switch below.
    stripe_live_payments: bool = False
    # Billing is disabled (503 billing_not_configured) while the key is empty.
    stripe_secret_key: str = ""
    # Signing secret of the webhook endpoint (whsec_...) for /v1/webhooks/billing.
    # Two, comma separated, are accepted while a secret is being rotated.
    # Without one nothing can be bought: a payment could not be applied.
    stripe_webhook_secret: str = ""
    # Seconds a signed webhook stays acceptable (replay window).
    stripe_webhook_tolerance_seconds: int = 300
    # Provider price ID -> plan or add-on version, comma separated:
    #   price_abc=plan:growth@1,price_def=addon:extra_seat@1
    # Entitlements come from the versioned plan/add-on, never from the price.
    stripe_prices: str = ""
    # Customer Portal configuration (bpc_...) made by scripts/stripe_setup.py:
    # plan switching off, cancellation at the period end. Empty: the account's
    # default configuration.
    stripe_portal_configuration: str = ""
    # Sales tax and VAT: "automatic" (Stripe Tax adds it at checkout; needs the
    # account's address and registrations in Stripe) or "none" (a decision that
    # no tax is due). Live payments need one of the two chosen.
    stripe_tax: Literal["", "automatic", "none"] = ""
    # Checkout asks buyers to accept /terms and /refunds. Needs the terms URL
    # in Stripe's public business details.
    stripe_require_terms: bool = False
    # Purchases, plan changes and portal sessions, per organization.
    billing_rate_per_org: str = "30/hour"
    # Checking a payment on return from the provider (the page polls).
    billing_confirm_rate_per_org: str = "120/hour"
    # Free trials one person may run at a time: with an unpaid trial (running
    # or ended) in this many workspaces they own, they cannot create another.
    # 0 = no limit. Not enforced while trials do not expire.
    trial_orgs_per_user: int = 1
    # Where Checkout and the Customer Portal send the browser back to.
    app_base_url: str = "http://localhost:3000"
    # After a failed renewal payment, checks keep running for this many days;
    # then new checks pause (read access and data are kept).
    payment_grace_days: int = 7
    # Admin alert when an organization's cost this cycle exceeds this share
    # of its monthly price (plan plus add-ons), in percent.
    cost_alert_share_pct: int = 20

    @property
    def alert_thresholds(self) -> list[int]:
        return sorted({int(t) for t in self.usage_alert_thresholds.split(",") if t.strip()})

    # OIDC providers. A provider is enabled when its client ID and secret are set.
    oidc_google_client_id: str = ""
    oidc_google_client_secret: str = ""
    oidc_google_metadata_url: str = "https://accounts.google.com/.well-known/openid-configuration"
    # Microsoft Entra ID, multi-tenant "common" endpoint (work and personal accounts).
    oidc_microsoft_client_id: str = ""
    oidc_microsoft_client_secret: str = ""
    oidc_microsoft_metadata_url: str = (
        "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration"
    )

    @property
    def private_host_allowlist(self) -> set[str]:
        return {h.strip().lower() for h in self.allow_private_hosts.split(",") if h.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
