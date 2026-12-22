"""Heartbeats: a timestamp in Redis that a healthy background process keeps
fresh. /v1/health/ready turns a stale one into a 503 for the uptime monitor.

* ``scheduler`` is written by the scheduling task every minute. It stops when
  Beat, the scheduler worker or its queue stops.
* ``http_worker`` is written by a small task that waits its turn in the page
  check queue. It stops when that worker is down or the queue is so long that
  the task expires (HTTP_CANARY_EXPIRES_S) before it is reached.
"""

from __future__ import annotations

import logging
import time

from comi_core import cache

log = logging.getLogger(__name__)

HTTP_CANARY_EXPIRES_S = 300
# Allowed age. The checks queue may legitimately be busy for a few minutes.
STALE_AFTER_S = {"scheduler": 180, "http_worker": 900}


def key(name: str) -> str:
    return f"comi:heartbeat:{name}"


def beat(name: str) -> None:
    try:
        cache.backend().set(key(name), str(time.time()), ex=86400)
    except Exception as exc:  # noqa: BLE001 - monitoring must not stop the work
        log.warning("%s heartbeat failed: %s", name, exc)


def age(name: str) -> float | None:
    """Seconds since the last beat, None if there is none. Raises if Redis is down."""
    raw = cache.backend().get(key(name))
    return max(0.0, time.time() - float(raw)) if raw else None


def fresh(name: str) -> bool:
    seconds = age(name)
    return seconds is not None and seconds < STALE_AFTER_S[name]
