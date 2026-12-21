"""Small shared cache in Redis for derived, non-tenant data (analysis of
public pages). A cache is an optimization only: any Redis error is logged
and treated as a miss, so the API keeps working without it."""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

from comi_core.settings import get_settings

log = logging.getLogger(__name__)


class Backend(Protocol):
    def get(self, key: str) -> bytes | str | None: ...
    def set(self, key: str, value: str, ex: int) -> Any: ...


_backend: Backend | None = None


def backend() -> Backend:
    global _backend
    if _backend is None:
        import redis

        _backend = redis.Redis.from_url(get_settings().redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)
    return _backend


def set_backend(b: Backend | None) -> None:
    """Swap the backend (tests)."""
    global _backend
    _backend = b


def get_json(key: str) -> Any | None:
    try:
        raw = backend().get(key)
    except Exception as exc:  # noqa: BLE001 - cache must never break a request
        log.warning("cache get failed: %s", exc)
        return None
    return json.loads(raw) if raw else None


def set_json(key: str, value: Any, ttl_s: int) -> None:
    if ttl_s <= 0:
        return
    try:
        backend().set(key, json.dumps(value, separators=(",", ":")), ex=ttl_s)
    except Exception as exc:  # noqa: BLE001
        log.warning("cache set failed: %s", exc)
