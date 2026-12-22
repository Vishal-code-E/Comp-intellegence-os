"""Counters and histograms shared by every process, kept in Redis.

The API runs several processes and the workers fork theirs, so in-process
counters would give a different answer on each scrape. Each process adds up
its own numbers and flushes them to one Redis hash; GET /metrics on any API
process then reports the whole deployment (see comi_api.routes.metrics).

Collection is off while COMI_METRICS_TOKEN is empty. Losing Redis never
affects a request: numbers wait in memory and go out with the next flush.
Labels must have few possible values (route templates, not URLs; no
organization IDs).
"""

from __future__ import annotations

import atexit
import json
import logging
import threading
from collections import defaultdict
from dataclasses import dataclass

from comi_core import cache
from comi_core.settings import get_settings

log = logging.getLogger(__name__)

KEY = "comi:metrics:v1"
FLUSH_INTERVAL_S = 5.0


@dataclass(frozen=True)
class Metric:
    help: str
    labels: tuple[str, ...]
    buckets: tuple[float, ...] = ()  # histogram upper bounds; empty means counter


METRICS: dict[str, Metric] = {
    "comi_http_requests": Metric("API requests by route and status.", ("method", "route", "status")),
    "comi_http_request_duration_seconds": Metric(
        "API response time.", ("method", "route"), (0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)),
    "comi_tasks": Metric("Background tasks by final state.", ("task", "state")),
    "comi_task_duration_seconds": Metric(
        "Background task run time.", ("task",), (0.1, 0.5, 1, 5, 15, 30, 60, 120, 300, 600)),
    "comi_task_wait_seconds": Metric(
        "Time a task waited in its queue.", ("queue",), (0.1, 1, 5, 15, 60, 300, 900, 3600)),
    "comi_checks": Metric("Page checks by outcome.", ("outcome",)),
    "comi_client_errors": Metric("Errors reported by the web app in the browser.", ("kind",)),
}

_lock = threading.Lock()
_pending: dict[str, float] = defaultdict(float)
_failing = False


def enabled() -> bool:
    return bool(get_settings().metrics_token)


def _field(name: str, labels: dict[str, str], part: str) -> str:
    metric = METRICS[name]
    if set(labels) != set(metric.labels):
        raise ValueError(f"{name} takes labels {metric.labels}")
    return json.dumps([name, [str(labels[k]) for k in metric.labels], part], separators=(",", ":"))


def inc(name: str, **labels: str) -> None:
    if not enabled():
        return
    field = _field(name, labels, "total")
    with _lock:
        _pending[field] += 1


def observe(name: str, value: float, **labels: str) -> None:
    if not enabled():
        return
    bound = next((str(float(b)) for b in METRICS[name].buckets if value <= b), "+Inf")
    bucket, total = _field(name, labels, bound), _field(name, labels, "sum")
    with _lock:
        _pending[bucket] += 1
        _pending[total] += max(0.0, value)


def flush() -> None:
    """Send this process's numbers to Redis; on failure keep them for next time."""
    global _failing
    with _lock:
        batch = dict(_pending)
        _pending.clear()
    if not batch:
        return
    try:
        pipe = cache.backend().pipeline(transaction=True)  # type: ignore[attr-defined]
        for field, amount in batch.items():
            pipe.hincrbyfloat(KEY, field, amount)
        pipe.execute()
        _failing = False
    except Exception as exc:  # noqa: BLE001 - monitoring must never break the work it measures
        with _lock:
            for field, amount in batch.items():
                _pending[field] += amount
        if not _failing:  # once per outage, not every few seconds
            log.warning("metrics flush failed: %s", type(exc).__name__)
        _failing = True


def start_background_flush() -> None:
    """For the API: requests only touch memory, a daemon thread writes to Redis."""
    if not enabled():
        return
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(FLUSH_INTERVAL_S):
            flush()

    threading.Thread(target=loop, name="metrics-flush", daemon=True).start()
    atexit.register(flush)


def read() -> dict[str, dict[tuple[str, ...], dict[str, float]]]:
    """Totals of the whole deployment: metric -> label values -> part -> value."""
    out: dict[str, dict[tuple[str, ...], dict[str, float]]] = {}
    for raw_field, raw_value in cache.backend().hgetall(KEY).items():  # type: ignore[attr-defined]
        name, labels, part = json.loads(raw_field)
        # Skip numbers written by a version with different metrics.
        if name in METRICS and len(labels) == len(METRICS[name].labels):
            out.setdefault(name, {}).setdefault(tuple(labels), {})[part] = float(raw_value)
    return out
