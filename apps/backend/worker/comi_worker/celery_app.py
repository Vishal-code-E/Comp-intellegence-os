"""Celery wiring: Beat ticks the scheduler; HTTP fetches and discovery run on
their own queue. Browser renders are requested by the HTTP worker over the
renderer's Unix socket (see render.py)."""

from __future__ import annotations

import logging
import os
import socket
import uuid

from celery import Celery
from sqlalchemy import select

from comi_core import heartbeat, metrics
from comi_core.db import session_scope
from comi_core.models import utcnow
from comi_core.production import enforce
from comi_core.settings import get_settings
from comi_worker import quota, telemetry  # noqa: F401 - telemetry connects its signals
from comi_worker.evidence import LocalEvidenceStore
from comi_worker.fetch import SafeFetcher
from comi_worker.robots import RobotsPolicy
from comi_worker.scheduler import WorkItem, execute, plan_due

log = logging.getLogger(__name__)
settings = get_settings()
enforce(settings)

app = Celery("comi", broker=settings.redis_url, backend=None)
app.conf.update(
    task_acks_late=True,  # idempotent tasks: redeliver on worker crash
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # With late acks, Redis redelivers a task not acked within this window, so
    # it must exceed the longest task (fetch time limit below) or tasks run twice.
    broker_transport_options={"visibility_timeout": 3600},
    broker_connection_retry_on_startup=True,
    task_time_limit=600,
    task_soft_time_limit=540,
    task_default_queue="scheduler",
    task_routes={"comi.fetch_source": {"queue": "http"}, "comi.discover_pages": {"queue": "http"},
                 "comi.http_heartbeat": {"queue": "http"}},
    beat_schedule={
        "schedule-tick": {"task": "comi.schedule_tick", "schedule": 60.0},
        # Waits in the same queue as page checks, so it goes stale when that queue is stuck.
        "http-heartbeat": {"task": "comi.http_heartbeat", "schedule": 60.0,
                           "options": {"expires": heartbeat.HTTP_CANARY_EXPIRES_S}},
        "relay-outbox": {"task": "comi.relay_outbox", "schedule": 30.0},
        "fan-out-notifications": {"task": "comi.fan_out_notifications", "schedule": 20.0},
        "reconcile-reservations": {"task": "comi.reconcile_reservations", "schedule": 900.0},
        "expire-invitations": {"task": "comi.expire_invitations", "schedule": 900.0},
        "roll-over-subscriptions": {"task": "comi.roll_over_subscriptions", "schedule": 300.0},
        "reconcile-billing": {"task": "comi.reconcile_billing", "schedule": 3600.0},
        "retry-billing-events": {"task": "comi.retry_billing_events", "schedule": 300.0},
        "cost-alerts": {"task": "comi.cost_alerts", "schedule": 3600.0},
        "remind-trials": {"task": "comi.remind_trials", "schedule": 3600.0},
        # Hourly, so a missed Monday run catches up the same day.
        "weekly-briefs": {"task": "comi.weekly_briefs", "schedule": 3600.0},
        "prune-expired": {"task": "comi.prune_expired", "schedule": 86400.0},
    },
)

_fetcher: SafeFetcher | None = None
_robots: RobotsPolicy | None = None


def _collectors() -> tuple[SafeFetcher, RobotsPolicy]:
    global _fetcher, _robots
    if _fetcher is None:
        _fetcher = SafeFetcher(settings)
        _robots = RobotsPolicy(_fetcher)
    assert _robots is not None
    return _fetcher, _robots


@app.task(name="comi.schedule_tick")
def schedule_tick() -> int:
    heartbeat.beat("scheduler")
    with session_scope() as session:
        plan = plan_due(session)
    for item in plan.items:
        fetch_source.delay(
            str(item.source_id), item.slot_key,
            [str(w) for w in item.watch_ids], [str(r) for r in item.reservation_ids],
        )
    return len(plan.items)


@app.task(name="comi.http_heartbeat")
def http_heartbeat() -> None:
    heartbeat.beat("http_worker")


@app.task(name="comi.fetch_source", bind=True, max_retries=40, soft_time_limit=240, time_limit=300)
def fetch_source(self, source_id: str, slot_key: str, watch_ids: list[str], reservation_ids: list[str]) -> str:
    fetcher, robots = _collectors()
    item = WorkItem(uuid.UUID(source_id), slot_key, [uuid.UUID(w) for w in watch_ids],
                    [uuid.UUID(r) for r in reservation_ids])
    owner = f"{socket.gethostname()}:{os.getpid()}"
    with session_scope() as session:
        outcome = execute(session, item, fetcher, robots, LocalEvidenceStore(settings.evidence_dir), owner=owner)
    if outcome.status == "leased":
        raise self.retry(countdown=10)
    metrics.inc("comi_checks", outcome="empty" if outcome.note == "extraction_empty" else outcome.status)
    return outcome.status


@app.task(name="comi.discover_pages", soft_time_limit=90, time_limit=100)
def discover_pages(job_id: str) -> str:
    from comi_worker.discovery import run_discovery_job

    return run_discovery_job(uuid.UUID(job_id))


@app.task(name="comi.relay_outbox")
def relay_outbox(batch: int = 100) -> int:
    """Deliver pending outbox rows through COMI_OUTBOX_SENDER (see outbox.py)."""
    from comi_worker.outbox import get_sender, relay

    with session_scope() as session:
        return relay(session, get_sender(settings), utcnow(), batch=batch,
                     max_attempts=settings.outbox_max_attempts, team_email=settings.team_email)


@app.task(name="comi.fan_out_notifications")
def fan_out_notifications(batch: int = 200) -> int:
    """Turn change, usage and billing outbox rows into in-app notifications."""
    from comi_worker.inbox import fan_out

    with session_scope() as session:
        return fan_out(session, utcnow(), batch=batch)


@app.task(name="comi.prune_expired")
def prune_expired() -> dict[str, int]:
    from comi_worker.retention import prune

    with session_scope() as session:
        counts = prune(session, utcnow(), settings)
    log.info("pruned %s", counts)
    return counts


@app.task(name="comi.reconcile_reservations")
def reconcile_reservations() -> int:
    """Release logical-check reservations left "reserved" by crashed workers
    (no debit) and charge renders whose worker was lost (reserved maximum)."""
    from datetime import timedelta
    from comi_worker.render_check import reconcile_renders

    with session_scope() as session:
        renders = reconcile_renders(session, settings.rate_card_version)
        return renders + quota.reconcile_stuck(session, timedelta(minutes=settings.stuck_reservation_minutes))


@app.task(name="comi.roll_over_subscriptions")
def roll_over_subscriptions() -> int:
    """Advance due subscriptions to their next cycle, apply scheduled plan
    changes (downgrades) at the boundary, and end unpaid trials."""
    from comi_worker.lifecycle import roll_over_due

    with session_scope() as session:
        return roll_over_due(session, utcnow())


@app.task(name="comi.remind_trials")
def remind_trials() -> int:
    from comi_worker.lifecycle import remind_trials as remind

    with session_scope() as session:
        return remind(session, utcnow())


@app.task(name="comi.weekly_briefs")
def weekly_briefs() -> int:
    """Queue Monday's brief emails (see briefs.py). No-op the rest of the week."""
    from comi_worker.briefs import queue_weekly_briefs

    with session_scope() as session:
        return queue_weekly_briefs(session, utcnow(), settings)


@app.task(name="comi.reconcile_billing")
def reconcile_billing() -> int:
    """Re-read live subscriptions from the payment provider and apply them
    (spec: "reconcile provider status regularly"). No-op without a provider."""
    from comi_worker.stripe_billing import build_gateway, reconcile

    gateway = build_gateway(settings)
    if gateway is None:
        return 0
    with session_scope() as session:
        return reconcile(session, gateway, utcnow())


@app.task(name="comi.retry_billing_events")
def retry_billing_events() -> int:
    """Reprocess stored webhook events that failed (e.g. an unmapped price)."""
    from comi_worker.stripe_billing import build_gateway, retry_failed

    gateway = build_gateway(settings)
    if gateway is None:
        return 0
    with session_scope() as session:
        gateway.ensure_prices(session)
        return retry_failed(session, utcnow(), gateway.api, live=gateway.live)


@app.task(name="comi.cost_alerts")
def cost_alerts() -> int:
    """Queue an operator alert for organizations whose cost this cycle
    exceeds COMI_COST_ALERT_SHARE_PCT of their monthly price."""
    from comi_worker.economics import record_cost_alerts

    with session_scope() as session:
        return record_cost_alerts(session, utcnow(), settings.cost_alert_share_pct)


@app.task(name="comi.expire_invitations")
def expire_invitations() -> int:
    """Expire pending invitations past their deadline, releasing their seats.
    (Seat counts already ignore expired invites; this makes status explicit.)"""
    from sqlalchemy import update

    from comi_core.models import Invitation

    now = utcnow()
    with session_scope() as session:
        result = session.execute(
            update(Invitation).where(Invitation.status == "pending", Invitation.expires_at <= now)
            .values(status="expired", updated_at=now)
        )
        return result.rowcount or 0
