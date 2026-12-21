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
    """The caller's address for per-IP limits and session records.

    Behind the Vercel rewrite (and any load balancer) every request arrives
    from a proxy, so the socket peer is the same for all users and per-IP
    limits would be shared by everyone. With COMI_TRUSTED_PROXY_HOPS=N the
    client is the Nth address from the right of X-Forwarded-For: entries to
    its right were appended by proxies we trust, entries to its left are
    client-supplied and ignored. With 0 (default) the header is ignored."""
    peer = request.client.host if request.client else "unknown"
    hops = get_settings().trusted_proxy_hops
    if hops <= 0:
        return peer
    chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    # The peer itself is the last proxy; it did not list itself in the header.
    chain.append(peer)
    if len(chain) <= hops:
        return chain[0]
    return chain[-(hops + 1)][:64]
