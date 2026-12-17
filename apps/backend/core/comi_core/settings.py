from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="COMI_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://comi:comi@localhost:5432/comi"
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
    # Plan code (latest version) given to new organizations until billing exists.
    default_plan_code: str = "starter"
    trial_days: int = 30

    # ------------------------------------------- plans and quotas (Step 2)
    # Quota alert thresholds (percent of logical checks per cycle).
    usage_alert_thresholds: str = "70,90,100"
    # Members suspended by a downgrade keep read access for this long.
    downgrade_grace_days: int = 14
    # Default per-source cost guardrail, US cents per UTC day.
    source_daily_cost_cap_minor: int = 50
    # Release quota reservations left "reserved" for longer than this.
    stuck_reservation_minutes: int = 60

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
