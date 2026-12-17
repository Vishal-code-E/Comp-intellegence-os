"""Operator console (spec Section 08 "Admin cost console").

Access: a signed-in platform staff user (``users.is_staff``, granted by an
operator, never through the API; CSRF applies to changes), or the shared
``COMI_ADMIN_TOKEN`` for scripts. Tenant roles (even Owner) grant nothing
here.
"""

from __future__ import annotations

import hmac
import uuid
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.orm import Session

from comi_contracts.admin import (
    AdminConsoleOut, ConsoleTotals, OrgCostRow, QueueHealth, SourceCostRow, SourcePauseIn, SourceStateOut,
)
from comi_core.models import (
    AuditLog, CostAllocation, Delivery, FetchRun, Organization, Outbox, PublicSource, QuotaReservation,
    UsageLedger, User, Watch, utcnow,
)
from comi_core.settings import get_settings
from comi_worker.plans import INACTIVE_WATCH_STATES
from comi_worker.scheduler import SCHEDULABLE
from comi_api.deps import csrf_ok, get_session, resolve_session
from comi_api.errors import ApiError, not_found
from comi_api.security import SESSION_COOKIE

router = APIRouter(prefix="/v1/admin", tags=["admin"])

OVERDUE_GRACE_S = 15 * 60
FAILED_RUN_STATES = ("failed", "blocked")
ZERO = Decimal("0")


@dataclass
class Operator:
    user: User | None  # None: the shared admin token


def require_staff(request: Request, db: Session = Depends(get_session)) -> Operator:
    token = request.headers.get("x-admin-token", "")
    if not token:
        found = resolve_session(db, request.cookies.get(SESSION_COOKIE))
        if found is not None:
            auth, user = found
            if not user.is_staff:
                raise ApiError(403, "staff_only", "the operator console is for platform staff")
            if not csrf_ok(request, auth):
                raise ApiError(403, "csrf_failed", "missing or invalid CSRF token")
            return Operator(user)
    expected = get_settings().admin_token
    if not expected:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "admin routes disabled")
    if not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    return Operator(None)


def _usd(value: Decimal | int | None) -> str:
    return str(Decimal(value or 0).quantize(Decimal("0.00000001")))


def _ratio(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def _age(now, ts) -> int | None:
    return int((now - ts).total_seconds()) if ts is not None else None


@router.get("/console", response_model=AdminConsoleOut)
def console(days: int = Query(default=30, ge=1, le=366), _: Operator = Depends(require_staff),
            db: Session = Depends(get_session)):
    """Cost by source and organization, render ratio, retry rate, shared-fetch
    savings and queue health over the last ``days`` days."""
    now = utcnow()
    since = now - timedelta(days=days)
    in_window = FetchRun.started_at >= since

    # Organizations served per run (allocations with an org).
    served = (
        select(CostAllocation.fetch_run_id.label("run_id"), func.count(CostAllocation.org_id).label("n"))
        .group_by(CostAllocation.fetch_run_id).subquery()
    )
    n_orgs = func.coalesce(served.c.n, 0)
    # A browser render is its own run (slot "render:…", linked from the check
    # through render_run_id). Counts are per check; cost and savings include
    # the render runs.
    is_check = ~FetchRun.slot_key.startswith("render:")
    run_rows = db.execute(
        select(
            FetchRun.source_id,
            func.sum(cast(is_check, Integer)),
            func.sum(cast(is_check & FetchRun.status.in_(FAILED_RUN_STATES), Integer)),
            func.sum(cast(is_check & ((FetchRun.render_run_id.is_not(None)) | (FetchRun.browser_ms > 0)), Integer)),
            func.sum(cast(is_check & (FetchRun.http_requests > 1), Integer)),
            func.coalesce(func.sum(FetchRun.estimated_cost_usd), 0),
            func.coalesce(func.sum(FetchRun.estimated_cost_usd * case((n_orgs > 1, n_orgs - 1), else_=0)), 0),
        )
        .outerjoin(served, served.c.run_id == FetchRun.id)
        .where(in_window).group_by(FetchRun.source_id)
    ).all()
    per_source = {r[0]: (r[1] or 0, *r[2:]) for r in run_rows}

    orgs_per_source = dict(db.execute(
        select(FetchRun.source_id, func.count(func.distinct(CostAllocation.org_id)))
        .join(CostAllocation, CostAllocation.fetch_run_id == FetchRun.id)
        .where(in_window, CostAllocation.org_id.is_not(None)).group_by(FetchRun.source_id)
    ).all())
    watches_per_source = dict(db.execute(
        select(Watch.source_id, func.count()).where(Watch.status.not_in(INACTIVE_WATCH_STATES))
        .group_by(Watch.source_id)
    ).all())

    source_ids = set(per_source) | set(watches_per_source)
    sources = db.execute(select(PublicSource).where(PublicSource.id.in_(source_ids))).scalars().all() \
        if source_ids else []
    source_rows = []
    for src in sources:
        runs, failed, rendered, retried, cost, savings = per_source.get(src.id, (0, 0, 0, 0, ZERO, ZERO))
        source_rows.append(SourceCostRow(
            source_id=src.id, canonical_url=src.canonical_url, host=src.host, policy_status=src.policy_status,
            policy_reason=src.policy_reason, health_status=src.health_status, last_success_at=src.last_success_at,
            active_watches=watches_per_source.get(src.id, 0), orgs_served=orgs_per_source.get(src.id, 0),
            runs=runs, failed_runs=failed or 0, render_ratio=_ratio(rendered or 0, runs),
            retry_rate=_ratio(retried or 0, runs), cost_usd=_usd(cost), shared_savings_usd=_usd(savings),
        ))
    source_rows.sort(key=lambda r: (Decimal(r.cost_usd), r.runs), reverse=True)

    org_rows = []
    alloc = db.execute(
        select(CostAllocation.org_id, Organization.name, func.sum(CostAllocation.amount_usd),
               func.count(func.distinct(CostAllocation.fetch_run_id)))
        .join(FetchRun, FetchRun.id == CostAllocation.fetch_run_id)
        .join(Organization, Organization.id == CostAllocation.org_id)
        .where(in_window).group_by(CostAllocation.org_id, Organization.name)
    ).all()
    committed = dict(db.execute(
        select(UsageLedger.org_id, func.sum(UsageLedger.quantity))
        .where(UsageLedger.created_at >= since, UsageLedger.metric == "checks_per_cycle")
        .group_by(UsageLedger.org_id)
    ).all())
    for org_id, name, amount, runs in alloc:
        org_rows.append(OrgCostRow(org_id=org_id, org_name=name, allocated_usd=_usd(amount), runs_served=runs,
                                   checks_committed=int(committed.get(org_id, 0))))
    org_rows.sort(key=lambda r: Decimal(r.allocated_usd), reverse=True)

    unallocated = db.execute(
        select(func.coalesce(func.sum(CostAllocation.amount_usd), 0))
        .join(FetchRun, FetchRun.id == CostAllocation.fetch_run_id)
        .where(in_window, CostAllocation.org_id.is_(None))
    ).scalar_one()
    total_runs = sum(r[0] for r in per_source.values())
    totals = ConsoleTotals(
        runs=total_runs, failed_runs=sum((r[1] or 0) for r in per_source.values()),
        cost_usd=_usd(sum((r[4] for r in per_source.values()), ZERO)),
        allocated_usd=_usd(sum((Decimal(r.allocated_usd) for r in org_rows), ZERO)),
        unallocated_usd=_usd(unallocated),
        render_ratio=_ratio(sum((r[2] or 0) for r in per_source.values()), total_runs),
        retry_rate=_ratio(sum((r[3] or 0) for r in per_source.values()), total_runs),
        shared_savings_usd=_usd(sum((r[5] for r in per_source.values()), ZERO)),
        deliveries=db.execute(select(func.count()).select_from(Delivery).where(Delivery.created_at >= since)
                              ).scalar_one(),
    )
    return AdminConsoleOut(generated_at=now, window_days=days, totals=totals, sources=source_rows, orgs=org_rows,
                           queue=_queue(db, now))


def _queue(db: Session, now) -> QueueHealth:
    due = (select(func.count(), func.min(Watch.next_due_at))
           .join(PublicSource, PublicSource.id == Watch.source_id)
           .where(Watch.status.in_(SCHEDULABLE), PublicSource.policy_status == "approved",
                  Watch.next_due_at <= now))
    due_now, oldest_due = db.execute(due).one()
    overdue = db.execute(
        select(func.count()).select_from(Watch).join(PublicSource, PublicSource.id == Watch.source_id)
        .where(Watch.status.in_(SCHEDULABLE), PublicSource.policy_status == "approved",
               Watch.next_due_at <= now - timedelta(seconds=OVERDUE_GRACE_S))
    ).scalar_one()
    stuck_cutoff = now - timedelta(minutes=get_settings().stuck_reservation_minutes)
    open_res, oldest_res, stuck = db.execute(
        select(func.count(), func.min(QuotaReservation.created_at),
               func.coalesce(func.sum(cast(QuotaReservation.created_at < stuck_cutoff, Integer)), 0))
        .where(QuotaReservation.status == "reserved")
    ).one()
    pending, oldest_outbox = db.execute(
        select(func.count(), func.min(Outbox.created_at)).where(Outbox.status == "pending")
    ).one()
    leased = db.execute(select(func.count()).select_from(FetchRun).where(FetchRun.status == "leased")).scalar_one()
    return QueueHealth(
        due_now=due_now, overdue=overdue,
        oldest_overdue_seconds=_age(now, oldest_due) if overdue else None, grace_seconds=OVERDUE_GRACE_S,
        reservations_open=open_res, stuck_reservations=int(stuck), oldest_reservation_seconds=_age(now, oldest_res),
        leased_runs=leased, outbox_pending=pending, oldest_outbox_seconds=_age(now, oldest_outbox),
    )


def _audit(db: Session, request: Request, op: Operator, action: str, src: PublicSource, reason: str | None) -> None:
    db.add(AuditLog(org_id=None, actor_user_id=op.user.id if op.user else None, action=action, target=str(src.id),
                    details={"reason": reason, "request_id": getattr(request.state, "request_id", None),
                             "via": "session" if op.user else "admin_token"}))


@router.post("/sources/{source_id}/pause", response_model=SourceStateOut)
def pause_source(source_id: uuid.UUID, body: SourcePauseIn, request: Request,
                 op: Operator = Depends(require_staff), db: Session = Depends(get_session)):
    """Stop collecting from an approved source for every tenant. Its watches
    are not scheduled and manual checks are refused until resumed."""
    src = db.get(PublicSource, source_id, with_for_update=True)
    if src is None:
        raise not_found("source")
    if src.policy_status != "approved":
        raise ApiError(409, "source_not_approved", f"only approved sources can be paused ({src.policy_status})",
                       {"policy_status": src.policy_status})
    src.policy_status, src.policy_reason = "paused", f"paused by operator: {body.reason}"
    _audit(db, request, op, "source.paused", src, body.reason)
    db.commit()
    return SourceStateOut(source_id=src.id, policy_status=src.policy_status, policy_reason=src.policy_reason)


@router.post("/sources/{source_id}/resume", response_model=SourceStateOut)
def resume_source(source_id: uuid.UUID, request: Request, op: Operator = Depends(require_staff),
                  db: Session = Depends(get_session)):
    src = db.get(PublicSource, source_id, with_for_update=True)
    if src is None:
        raise not_found("source")
    if src.policy_status != "paused":
        raise ApiError(409, "source_not_paused", "the source is not paused by an operator",
                       {"policy_status": src.policy_status})
    src.policy_status, src.policy_reason = "approved", None
    _audit(db, request, op, "source.resumed", src, None)
    db.commit()
    return SourceStateOut(source_id=src.id, policy_status=src.policy_status, policy_reason=src.policy_reason)
