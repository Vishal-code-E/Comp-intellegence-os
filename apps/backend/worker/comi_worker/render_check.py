"""Reserve browser time and account for each physical render independently."""

from __future__ import annotations

import math
import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from comi_core.db import session_scope
from comi_core.models import FetchRun, PublicSource, QuotaReservation, Watch, utcnow
from comi_worker import guardrails, plans, quota
from comi_worker.fetch import FetchResult
from comi_worker.ledger import allocate_costs, record_resources
from comi_worker.render import TIMEOUT_SECONDS, Renderer, RenderResult


def _lock_budget(session: Session, org_id: uuid.UUID) -> None:
    # This namespace is only used by browser budget writers. It serializes
    # concurrent renders without locking scheduler rows.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(org_id), 17041))))


def render_for_analysis(org_id: uuid.UUID, renderer: Renderer, initial: FetchResult) -> RenderResult:
    """Render a page for paste-and-analyze, charged to the organization's
    browser seconds like a check's render. Like the rest of an analysis it is
    not in the resource ledger (there is no source to attach it to)."""
    with session_scope() as session:
        now = utcnow()
        _lock_budget(session, org_id)
        decision = guardrails.check_browser_allowance(session, org_id, TIMEOUT_SECONDS, now)
        if not decision.allowed:
            return RenderResult(decision.reason or "no_browser_allowance")
        hold = QuotaReservation(
            org_id=org_id, period=plans.current_cycle(session, org_id, now).key,
            logical_check_id=f"render:analyze:{uuid.uuid4()}", metric=plans.BROWSER_SECONDS,
            quantity=TIMEOUT_SECONDS,
        )
        session.add(hold)
        session.flush()
        hold_id = hold.id
    result = renderer(initial)
    with session_scope() as session:
        hold = session.get(QuotaReservation, hold_id)
        if hold is not None and result.attempted:
            hold.quantity = _charged_seconds(result)
            quota.commit(session, hold, None)
        elif hold is not None:
            quota.release(session, hold)
    return result


def _charged_seconds(result: RenderResult) -> int:
    return math.ceil(max(1, min(result.duration_ms, TIMEOUT_SECONDS * 1000)) / 1000)


def render_check(
    session: Session, run: FetchRun, source: PublicSource, watch_ids: list[uuid.UUID],
    initial: FetchResult, renderer: Renderer, rate_version: str,
) -> tuple[RenderResult, list[uuid.UUID]]:
    watches = session.scalars(select(Watch).where(Watch.id.in_(watch_ids), Watch.source_id == source.id)).all()
    org_ids = sorted({watch.org_id for watch in watches})
    denied: dict[uuid.UUID, str] = {}
    with Session(session.get_bind()) as budget:
        now = utcnow()
        holds = []
        for org_id in org_ids:
            _lock_budget(budget, org_id)
            decision = guardrails.check_browser_render(budget, org_id, source, TIMEOUT_SECONDS, now)
            if not decision.allowed:
                denied[org_id] = decision.reason
                continue
            holds.append(QuotaReservation(
                org_id=org_id, period=plans.current_cycle(budget, org_id, now).key,
                logical_check_id=f"render:{run.id}:{run.attempt}:{org_id}",
                metric=plans.BROWSER_SECONDS, quantity=TIMEOUT_SECONDS,
            ))

        if not holds:
            result, rendered = RenderResult("no_browser_allowance"), []
        else:
            render_run = FetchRun(source_id=source.id, slot_key=f"render:{run.id}:{run.attempt}",
                                  status="leased", attempt=1)
            budget.add(render_run)
            budget.flush()
            render_id = render_run.id
            for hold in holds:
                hold.fetch_run_id = render_id
            budget.add_all(holds)
            budget.commit()

            result = renderer(initial)
            settle_render(budget, render_id, result, rate_version)
            budget.commit()
            run.render_run_id = render_id
            rendered = [watch.id for watch in watches if watch.org_id not in denied and result.status == "rendered"]

    for watch in watches:
        watch.render_status = denied.get(watch.org_id, result.status)
    return result, rendered


def settle_render(session: Session, render_id: uuid.UUID, result: RenderResult, rate_version: str) -> None:
    run = session.get(FetchRun, render_id, with_for_update=True)
    if run is None or run.status != "leased":
        return
    run.status = "succeeded" if result.status == "rendered" else "failed"
    run.error = None if run.status == "succeeded" else result.status
    run.finished_at = utcnow()
    if result.attempted:
        run.browser_ms = max(1, min(result.duration_ms, TIMEOUT_SECONDS * 1000))
        run.duration_ms = run.browser_ms
        run.http_requests = result.requests
        run.bytes = result.bytes_read
    org_ids = []
    for hold in session.scalars(select(QuotaReservation).where(QuotaReservation.fetch_run_id == render_id)):
        if result.attempted:
            hold.quantity = _charged_seconds(result)
            quota.commit(session, hold, render_id)
            org_ids.append(hold.org_id)
        else:
            quota.release(session, hold)
    if result.attempted:
        record_resources(session, run, rate_version)
        allocate_costs(session, run, org_ids)


def reconcile_renders(session: Session, rate_version: str) -> int:
    """Charge the reserved maximum after worker loss, when measurement is unavailable."""
    cutoff = utcnow() - timedelta(minutes=5)
    ids = session.scalars(select(FetchRun.id).where(
        FetchRun.status == "leased", FetchRun.slot_key.startswith("render:"), FetchRun.started_at < cutoff,
    ).with_for_update(skip_locked=True)).all()
    for render_id in ids:
        settle_render(session, render_id, RenderResult(
            "render_interrupted", duration_ms=TIMEOUT_SECONDS * 1000, attempted=True,
        ), rate_version)
    return len(ids)


def previously_rendered(session: Session, run: FetchRun, watch_ids: list[uuid.UUID]) -> list[uuid.UUID]:
    return list(session.scalars(select(Watch.id).where(
        Watch.id.in_(watch_ids), Watch.source_id == run.source_id,
        Watch.org_id.in_(select(QuotaReservation.org_id).where(
            QuotaReservation.fetch_run_id == run.render_run_id,
            QuotaReservation.metric == plans.BROWSER_SECONDS,
            QuotaReservation.status == "committed",
        )),
    )))
