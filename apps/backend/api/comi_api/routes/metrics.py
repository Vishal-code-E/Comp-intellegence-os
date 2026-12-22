"""GET /metrics in the Prometheus text format, for any scraper that can send a
bearer token. It is outside /v1 so the public site does not proxy it, and it
answers 404 while COMI_METRICS_TOKEN is empty."""

from __future__ import annotations

import hmac
import logging
from collections.abc import Iterator

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, HistogramMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from comi_core import cache, heartbeat, metrics
from comi_core.db import session_scope
from comi_core.models import BillingEvent, Outbox, utcnow
from comi_core.settings import get_settings
from comi_api.errors import ApiError, not_found
from comi_api.routes.admin import count_overdue_watches

log = logging.getLogger(__name__)

router = APIRouter(tags=["health"], include_in_schema=False)

QUEUES = ("http", "scheduler")


def _gauge(name: str, help_: str, value: float) -> GaugeMetricFamily:
    return GaugeMetricFamily(name, help_, value=value)


class _Deployment(Collector):
    """Reads Redis and the database at scrape time. If one is down the scrape
    still succeeds and says so in comi_redis_up / comi_database_up."""

    def describe(self) -> list:
        return []

    def collect(self) -> Iterator:
        for name, help_, read in (("comi_redis_up", "Redis answers (1) or not (0).", self._redis),
                                  ("comi_database_up", "The database answers (1) or not (0).", self._database)):
            try:
                families = read()
                up = 1
            except Exception as exc:  # noqa: BLE001
                log.warning("metrics: %s read failed: %s", name, type(exc).__name__)
                families, up = [], 0
            yield _gauge(name, help_, up)
            yield from families

    def _redis(self) -> list:
        r = cache.backend()
        depth = GaugeMetricFamily("comi_queue_depth", "Tasks waiting in a queue.", labels=["queue"])
        for queue in QUEUES:
            depth.add_metric([queue], r.llen(queue))  # type: ignore[attr-defined]
        beats = GaugeMetricFamily("comi_heartbeat_age_seconds", "Seconds since a background process last reported.",
                                  labels=["process"])
        for name in heartbeat.STALE_AFTER_S:
            age = heartbeat.age(name)
            beats.add_metric([name], float("inf") if age is None else age)
        return [depth, beats, *_recorded()]

    def _database(self) -> list:
        with session_scope() as db:
            return _database_gauges(db)


def _recorded() -> list:
    out = []
    for name, series in metrics.read().items():
        spec = metrics.METRICS[name]
        if not spec.buckets:
            counter = CounterMetricFamily(name, spec.help, labels=spec.labels)
            for labels, parts in series.items():
                counter.add_metric(labels, parts.get("total", 0.0))
            out.append(counter)
            continue
        histogram = HistogramMetricFamily(name, spec.help, labels=spec.labels)
        for labels, parts in series.items():
            running, buckets = 0.0, []
            for bound in [*(str(float(b)) for b in spec.buckets), "+Inf"]:
                running += parts.get(bound, 0.0)
                buckets.append((bound, running))
            histogram.add_metric(labels, buckets, parts.get("sum", 0.0))
        out.append(histogram)
    return out


def _database_gauges(db: Session) -> list:
    now = utcnow()
    pending, oldest = db.execute(
        select(func.count(), func.min(Outbox.created_at)).where(Outbox.status == "pending")).one()
    dead = db.execute(select(func.count()).select_from(Outbox).where(Outbox.status == "dead")).scalar_one()
    outbox = GaugeMetricFamily("comi_outbox_messages", "Emails and alerts not delivered.", labels=["status"])
    outbox.add_metric(["pending"], pending)
    outbox.add_metric(["dead"], dead)
    failed_billing = db.execute(
        select(func.count()).select_from(BillingEvent).where(BillingEvent.status == "failed")).scalar_one()
    return [
        outbox,
        _gauge("comi_outbox_oldest_pending_seconds", "Age of the oldest message waiting to be sent.",
               (now - oldest).total_seconds() if oldest else 0),
        _gauge("comi_watches_overdue", "Watched pages whose check is late.", count_overdue_watches(db, now)),
        _gauge("comi_billing_events_failed", "Payment webhooks that could not be processed.", failed_billing),
    ]


@router.get("/metrics")
def read_metrics(request: Request) -> Response:
    token = get_settings().metrics_token
    if not token:
        raise not_found("page")
    given = request.headers.get("authorization", "")
    if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
        raise ApiError(401, "unauthenticated", "a valid metrics token is required")
    registry = CollectorRegistry()
    registry.register(_Deployment())
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)
