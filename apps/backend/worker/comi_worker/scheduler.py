"""Due-watch scheduling with shared collection (Section 04 "Shared collection
rules", Section 06 quota enforcement).

plan_due: lock due watches, reserve one logical check per watch, group
    compatible watches by source into one physical work item per slot.
execute: run the physical check once, then commit or release each watch's
    reservation and allocate the run's cost across served organizations.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_core.models import FetchRun, PublicSource, QuotaReservation, Watch, utcnow
from comi_core.settings import Settings, get_settings
from comi_worker import billing, quota
from comi_worker.evidence import EvidenceStore
from comi_worker.fetch import SafeFetcher
from comi_worker.ledger import allocate_costs
from comi_worker.pipeline import CheckOutcome, run_check
from comi_worker.render import Renderer
from comi_worker.robots import RobotsPolicy

SCHEDULABLE = ("active", "baseline_pending", "quota_exhausted", "stale", "failed")


@dataclass
class WorkItem:
    source_id: uuid.UUID
    slot_key: str
    watch_ids: list[uuid.UUID] = field(default_factory=list)
    reservation_ids: list[uuid.UUID] = field(default_factory=list)


@dataclass
class PlanResult:
    items: list[WorkItem]
    quota_denied: list[uuid.UUID]
    # Due watches of organizations whose checks are paused by billing
    # (payment overdue past grace, or subscription canceled): no check is
    # reserved and the next attempt waits one interval.
    billing_paused: list[uuid.UUID] = field(default_factory=list)


def slot_key_for(now: datetime) -> str:
    """Compatible watches due within the same UTC hour share one fetch."""
    return now.strftime("%Y%m%dT%H")


def logical_check_id(watch: Watch, now: datetime) -> str:
    bucket = int(now.timestamp()) // watch.interval_seconds
    return f"{watch.id}:{bucket}"


def plan_due(session: Session, now: datetime | None = None, limit: int = 500) -> PlanResult:
    now = now or utcnow()
    watches = session.execute(
        select(Watch)
        .join(PublicSource, PublicSource.id == Watch.source_id)
        .where(
            Watch.status.in_(SCHEDULABLE),
            Watch.next_due_at <= now,
            PublicSource.policy_status == "approved",
        )
        .order_by(Watch.next_due_at)
        .limit(limit)
        .with_for_update(of=Watch, skip_locked=True)
    ).scalars().all()
    items: dict[uuid.UUID, WorkItem] = {}
    denied: list[uuid.UUID] = []
    paused = billing.paused_orgs(session, {w.org_id for w in watches}, now)
    billing_paused: list[uuid.UUID] = []
    slot = slot_key_for(now)
    for watch in watches:
        if watch.org_id in paused:
            watch.next_due_at = now + timedelta(seconds=watch.interval_seconds)
            billing_paused.append(watch.id)
            continue
        reservation = quota.reserve(session, watch.org_id, logical_check_id(watch, now), watch.id, now)
        watch.next_due_at = now + timedelta(seconds=watch.interval_seconds)
        if reservation is None:
            watch.status = "quota_exhausted"
            watch.status_reason = "check quota exhausted for current cycle"
            denied.append(watch.id)
            continue
        if watch.status == "quota_exhausted":
            watch.status = "active"
            watch.status_reason = None
        watch.last_checked_at = now
        item = items.setdefault(watch.source_id, WorkItem(source_id=watch.source_id, slot_key=slot))
        item.watch_ids.append(watch.id)
        item.reservation_ids.append(reservation.id)
    session.commit()
    return PlanResult(items=list(items.values()), quota_denied=denied, billing_paused=billing_paused)


def execute(
    session: Session,
    item: WorkItem,
    fetcher: SafeFetcher,
    robots: RobotsPolicy,
    evidence: EvidenceStore,
    owner: str = "worker",
    settings: Settings | None = None,
    renderer: Renderer | None = None,
) -> CheckOutcome:
    settings = settings or get_settings()
    outcome = run_check(
        session, item.source_id, item.slot_key, fetcher, robots, evidence,
        served_watch_ids=item.watch_ids, owner=owner, settings=settings, renderer=renderer,
    )
    if outcome.status == "leased":
        return outcome
    reservations = session.execute(
        select(QuotaReservation).where(QuotaReservation.id.in_(item.reservation_ids))
    ).scalars().all()
    served_orgs: list[uuid.UUID] = []
    for res in reservations:
        if outcome.successful and res.watch_id not in outcome.skipped_watch_ids:
            if quota.commit(session, res, outcome.run_id):
                served_orgs.append(res.org_id)
        else:
            quota.release(session, res)
    if not outcome.duplicate:
        run = session.get(FetchRun, outcome.run_id)
        assert run is not None
        allocate_costs(session, run, served_orgs, outcome.fetch_attempts)
    session.commit()
    return outcome
