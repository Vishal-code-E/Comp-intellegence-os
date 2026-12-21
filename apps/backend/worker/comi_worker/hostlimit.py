"""Politeness limit per competitor host, shared by every process.

Scheduled checks, discovery and paste-and-analyze all fetch independently;
without a shared limit, many organizations tracking the same competitor can
hit its site in a burst, which is how crawlers get blocked. Counters live in
COMI_RATE_LIMIT_STORAGE (Redis in production) so the API and all workers
share them. A request over the limit waits briefly for the window to open,
then fails as a transient error so the normal retry and backoff apply.
"""

from __future__ import annotations

import time
from typing import Callable

from limits import RateLimitItem, parse
from limits.storage import storage_from_string
from limits.strategies import MovingWindowRateLimiter

from comi_core.settings import Settings

MAX_WAIT_S = 10.0
_storages: dict[str, object] = {}


def _storage(uri: str):
    # One storage (and Redis connection pool) per URI per process; the API
    # builds a fetcher per analyze request.
    if uri not in _storages:
        _storages[uri] = storage_from_string(uri)
    return _storages[uri]


class HostLimiter:
    def __init__(self, settings: Settings, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.time) -> None:
        self.item: RateLimitItem | None = parse(settings.host_fetch_rate) if settings.host_fetch_rate else None
        self._limiter = (MovingWindowRateLimiter(_storage(settings.rate_limit_storage))
                         if self.item else None)
        self.sleep = sleep
        self.clock = clock

    def acquire(self, host: str) -> bool:
        """Take one request slot for ``host``; False if none opened within MAX_WAIT_S."""
        if self._limiter is None or self.item is None:
            return True
        key = host.lower()
        waited = 0.0
        while True:
            if self._limiter.hit(self.item, "host-fetch", key):
                return True
            reset_at, _remaining = self._limiter.get_window_stats(self.item, "host-fetch", key)
            pause = min(max(0.2, reset_at - self.clock()), MAX_WAIT_S - waited)
            if pause <= 0:
                return False
            self.sleep(pause)
            waited += pause
