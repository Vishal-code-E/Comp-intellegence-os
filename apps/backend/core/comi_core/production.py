"""Startup guard: with COMI_ENV=production, refuse settings that are only
safe on a developer machine. Every problem is reported at once so a deploy
fails with the full list instead of one item per attempt."""

from __future__ import annotations

from comi_core.settings import Settings


class UnsafeProductionConfig(RuntimeError):
    pass


def problems(s: Settings) -> list[str]:
    if s.env != "production":
        return []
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
    if "comi:comi@" in s.database_url:
        out.append("COMI_DATABASE_URL uses the development credentials")
    if s.admin_token and len(s.admin_token) < 32:
        out.append("COMI_ADMIN_TOKEN must be 32+ characters or empty")
    if s.metrics_token and len(s.metrics_token) < 32:
        out.append("COMI_METRICS_TOKEN must be 32+ characters or empty")
    return out


def enforce(s: Settings) -> None:
    found = problems(s)
    if found:
        raise UnsafeProductionConfig("unsafe production configuration:\n- " + "\n- ".join(found))
