"""Rate limiting with the ``limits`` library (moving window). Storage comes
from COMI_RATE_LIMIT_STORAGE so API replicas can share counters in Redis."""

from __future__ import annotations

import time

from limits import parse
from limits.storage import storage_from_string
from limits.strategies import MovingWindowRateLimiter
from fastapi import Request

from comi_core.settings import get_settings
from comi_api.errors import ApiError

_limiter: MovingWindowRateLimiter | None = None
_storage_uri: str | None = None


def limiter() -> MovingWindowRateLimiter:
    global _limiter, _storage_uri
    uri = get_settings().rate_limit_storage
    if _limiter is None or uri != _storage_uri:
        _limiter = MovingWindowRateLimiter(storage_from_string(uri))
        _storage_uri = uri
    return _limiter


def reset() -> None:
    """Clear all counters (tests)."""
    limiter().storage.reset()


def hit(rate: str, *identifiers: str) -> None:
    """Consume one unit of ``rate`` for the identifiers or raise 429."""
    item = parse(rate)
    lim = limiter()
    if not lim.hit(item, *identifiers):
        reset_at, _remaining = lim.get_window_stats(item, *identifiers)
        retry = max(1, int(reset_at - time.time()))
        raise ApiError(429, "rate_limited", "too many requests; retry later",
                       details={"limit": rate}, headers={"retry-after": str(retry)})


def client_ip(request: Request) -> str:
    # Deployments behind a proxy should run uvicorn with --proxy-headers and a
    # trusted --forwarded-allow-ips so request.client reflects the real client.
    return request.client.host if request.client else "unknown"
