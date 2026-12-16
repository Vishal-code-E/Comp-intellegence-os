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

    @property
    def private_host_allowlist(self) -> set[str]:
        return {h.strip().lower() for h in self.allow_private_hosts.split(",") if h.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
