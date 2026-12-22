"""Watches: add an approved URL (MON-01), schedule, pause, archive, and run
quota-reserved manual checks."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from comi_contracts.tenant import CheckAccepted, WatchCreate, WatchOut, WatchUpdate
from comi_core.models import PublicSource, Watch, utcnow
from comi_core.settings import get_settings
from comi_worker import billing, quota
from comi_worker.pipeline import register_source
from comi_worker.projection import PROJECTED_STATES, Schedule
from comi_worker.safety import UnsafeURLError
from comi_worker.scheduler import SCHEDULABLE, WorkItem
from comi_api import entitlements as ent
from comi_api import ratelimit
from comi_api.deps import ALL_ROLES, MANAGE_WATCHES, OrgContext, audit, get_session, lock_org, require
from comi_api.dispatch import Dispatcher, collectors, get_dispatcher
from comi_api.errors import ApiError, conflict, not_found
from comi_api.routes.competitors import get_competitor

router = APIRouter(prefix="/v1/orgs/{org_id}/watches", tags=["watches"])

RENDER_PROFILE = "http"


STALE_GRACE = timedelta(hours=1)
RENDER_REASONS = {
    "no_browser_allowance": "This page requires browser rendering. Your plan has no browser allowance.",
    "browser_seconds_exhausted": "The workspace has used its browser allowance for this cycle.",
    "source_cost_cap_reached": "This page has reached its daily rendering cost limit.",
    "render_blocked": "Browser rendering was blocked by the site or its collection policy.",
    "render_timeout": "Browser rendering timed out.",
    "render_request_limit": "Browser rendering reached its request or transfer limit.",
    "render_unavailable": "Browser rendering is temporarily unavailable.",
    "render_failed": "The browser could not render this page.",
    "render_content_unavailable": "The browser rendered the page, but no watchable content was found.",
}


def display_status(w: Watch, src: PublicSource, now: datetime,
                   billing_paused: str | None = None) -> tuple[str, str | None]:
    """The watch state shown to tenants (spec Section 08). Stored states are
    kept; a running watch is reported as ``paused`` while billing pauses
    the organization's checks or an operator has paused its source,
    ``failed`` while its source keeps failing, and ``stale`` when no check
    has succeeded for two intervals plus an hour."""
    if w.status not in ("active", "baseline_pending", "quota_exhausted"):
        return w.status, w.status_reason
    if billing_paused:
        return "paused", billing_paused
    if w.status == "quota_exhausted":
        return w.status, w.status_reason
    if src.policy_status == "paused":
        return "paused", src.policy_reason
    if w.render_status in RENDER_REASONS:
        return "failed", RENDER_REASONS[w.render_status]
    if src.health_status == "failing":
        return "failed", "recent checks of this page failed; we keep retrying on schedule"
    since = src.last_success_at or w.created_at
    if now - since > 2 * timedelta(seconds=w.interval_seconds) + STALE_GRACE:
        return "stale", "no successful check for more than two intervals"
    return w.status, w.status_reason


def paused_by_billing(db: Session, org_id: uuid.UUID, now: datetime) -> str | None:
    """The reason shown on watches while billing pauses checks, else None."""
    st = billing.org_billing_state(db, org_id, now)
    return None if st.checks_allowed else billing.REASON_TEXT.get(st.reason or "", "Checks are paused by billing.")


def watch_out(w: Watch, src: PublicSource, now: datetime | None = None,
              billing_paused: str | None = None) -> WatchOut:
    state, reason = display_status(w, src, now or utcnow(), billing_paused)
    return WatchOut(
        id=w.id, competitor_id=w.competitor_id, source_id=w.source_id, url=src.canonical_url,
        page_type=src.adapter,
        render_profile=w.render_profile, interval_seconds=w.interval_seconds, status=state,
        rendered=w.rendered, render_status=w.render_status,
        status_reason=reason, next_due_at=w.next_due_at, last_checked_at=w.last_checked_at,
        last_success_at=src.last_success_at, source_policy_status=src.policy_status,
        source_health_status=src.health_status, created_at=w.created_at,
    )


def get_watch(db: Session, org_id: uuid.UUID, watch_id: uuid.UUID, lock: bool = False
              ) -> tuple[Watch, PublicSource]:
    stmt = (select(Watch, PublicSource).join(PublicSource, PublicSource.id == Watch.source_id)
            .where(Watch.id == watch_id, Watch.org_id == org_id))
    row = db.execute(stmt.with_for_update(of=Watch) if lock else stmt).first()
    if row is None:
        raise not_found("watch")
    return row[0], row[1]


def _start_status(src: PublicSource) -> str:
    # A new subscriber to a source that already has a verified baseline is
    # active immediately; otherwise it waits for the first observation.
    return "active" if src.baseline_observation_id is not None else "baseline_pending"


@router.get("", response_model=list[WatchOut])
def list_watches(competitor_id: uuid.UUID | None = None,
                 status: Literal["current", "archived", "all"] = "current",
                 ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session)):
    stmt = (select(Watch, PublicSource).join(PublicSource, PublicSource.id == Watch.source_id)
            .where(Watch.org_id == ctx.org_id))
    if competitor_id is not None:
        stmt = stmt.where(Watch.competitor_id == competitor_id)
    if status == "current":
        stmt = stmt.where(Watch.status != "archived")
    elif status == "archived":
        stmt = stmt.where(Watch.status == "archived")
    now = utcnow()
    paused = paused_by_billing(db, ctx.org_id, now)
    return [watch_out(w, s, now, paused) for w, s in db.execute(stmt.order_by(Watch.created_at, Watch.id)).all()]


@router.post("", response_model=WatchOut, status_code=201)
def create_watch(body: WatchCreate, request: Request, ctx: OrgContext = Depends(require(*MANAGE_WATCHES)),
                 db: Session = Depends(get_session)):
    """Validate the URL and robots policy (MON-01) and subscribe this org to
    the shared source. Disallowed, blocked or unsafe URLs are rejected (422),
    never bypassed. 409 on page limit, interval below the plan minimum, an
    existing watch for the same source, or a schedule whose projected checks
    per cycle exceed the allowance (try it first with POST …/usage/preview)."""
    now = utcnow()
    comp = get_competitor(db, ctx.org_id, body.competitor_id)
    if comp.status != "active":
        raise conflict("competitor_archived", "cannot add watches to an archived competitor")
    interval = body.interval_seconds or ent.default_interval(db, ctx.org_id, now)
    ent.ensure_interval(db, ctx.org_id, interval, now)
    # Cheap pre-checks so a full plan does not trigger network work.
    ent.ensure(db, ctx.org_id, ent.ACTIVE_PAGES, ent.active_pages(db, ctx.org_id), now)
    ent.ensure_projection(db, ctx.org_id, now, add=[Schedule(interval)])

    fetcher, robots = collectors()
    try:
        src = register_source(db, body.url, robots, locale=body.locale, region=body.region,
                              render_profile=RENDER_PROFILE, page_type=body.page_type)
        db.commit()  # the shared source registry is tenant-neutral
    except UnsafeURLError as exc:
        db.rollback()
        raise ApiError(422, exc.reason, str(exc), {"field": "url"})
    finally:
        fetcher.close()
    if src.policy_status != "approved":
        raise ApiError(422, f"source_{src.policy_status}",
                       f"this URL cannot be monitored ({src.policy_status}): {src.policy_reason or 'policy'}",
                       {"field": "url", "policy_status": src.policy_status, "reason": src.policy_reason})

    lock_org(db, ctx.org_id)
    ent.ensure(db, ctx.org_id, ent.ACTIVE_PAGES, ent.active_pages(db, ctx.org_id), now)
    ent.ensure_projection(db, ctx.org_id, now, add=[Schedule(interval)])
    existing = db.execute(
        select(Watch.id).where(Watch.org_id == ctx.org_id, Watch.source_id == src.id,
                               Watch.render_profile == RENDER_PROFILE, Watch.status != "archived")
    ).first()
    if existing is not None:
        raise conflict("duplicate_watch", "this organization already watches this page",
                       {"watch_id": str(existing[0])})
    watch = Watch(org_id=ctx.org_id, competitor_id=comp.id, source_id=src.id, render_profile=RENDER_PROFILE,
                  interval_seconds=interval, status=_start_status(src), next_due_at=now)
    db.add(watch)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("duplicate_watch", "this organization already watches this page")
    audit(db, request, "watch.created", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=watch.id,
          details={"url": src.canonical_url, "page_type": src.adapter, "interval_seconds": interval, "competitor_id": str(comp.id)})
    db.commit()
    return watch_out(watch, src)


@router.get("/{watch_id}", response_model=WatchOut)
def read_watch(watch_id: uuid.UUID, ctx: OrgContext = Depends(require(*ALL_ROLES)),
               db: Session = Depends(get_session)):
    now = utcnow()
    return watch_out(*get_watch(db, ctx.org_id, watch_id), now, paused_by_billing(db, ctx.org_id, now))


@router.patch("/{watch_id}", response_model=WatchOut)
def update_watch(watch_id: uuid.UUID, body: WatchUpdate, request: Request,
                 ctx: OrgContext = Depends(require(*MANAGE_WATCHES)), db: Session = Depends(get_session)):
    now = utcnow()
    lock_org(db, ctx.org_id)
    watch, src = get_watch(db, ctx.org_id, watch_id, lock=True)
    if watch.status == "archived":
        raise conflict("watch_archived", "archived watches cannot be changed")
    changes: dict[str, object] = {}
    if body.interval_seconds is not None and body.interval_seconds != watch.interval_seconds:
        ent.ensure_interval(db, ctx.org_id, body.interval_seconds, now)
        if watch.status in PROJECTED_STATES and body.status not in ("paused", "archived"):
            ent.ensure_projection(db, ctx.org_id, now, changes={watch.id: body.interval_seconds})
        watch.interval_seconds = changes["interval_seconds"] = body.interval_seconds
        if watch.last_checked_at is not None:
            watch.next_due_at = watch.last_checked_at + timedelta(seconds=body.interval_seconds)
    if body.status == "paused" and watch.status != "paused":
        watch.status, watch.status_reason = "paused", "paused by user"
        changes["status"] = "paused"
    elif body.status == "active" and watch.status == "paused":
        comp = get_competitor(db, ctx.org_id, watch.competitor_id)
        if comp.status != "active":
            raise conflict("competitor_archived", "the competitor is archived")
        if src.policy_status != "approved":
            raise conflict("source_not_approved", f"the source is {src.policy_status} and cannot be resumed")
        ent.ensure(db, ctx.org_id, ent.ACTIVE_PAGES, ent.active_pages(db, ctx.org_id), now)
        ent.ensure_interval(db, ctx.org_id, watch.interval_seconds, now)
        ent.ensure_projection(db, ctx.org_id, now, changes={watch.id: watch.interval_seconds})
        watch.status, watch.status_reason, watch.next_due_at = _start_status(src), None, now
        changes["status"] = watch.status
    elif body.status == "active" and watch.status == "blocked":
        raise conflict("watch_blocked", "the source blocks or disallows collection; it cannot be resumed")
    elif body.status == "archived":
        watch.status, watch.status_reason = "archived", "archived by user"
        changes["status"] = "archived"
    audit(db, request, "watch.updated", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=watch.id,
          details=changes)
    db.commit()
    return watch_out(watch, src)


@router.delete("/{watch_id}", response_model=WatchOut)
def archive_watch(watch_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(require(*MANAGE_WATCHES)),
                  db: Session = Depends(get_session)):
    watch, src = get_watch(db, ctx.org_id, watch_id, lock=True)
    if watch.status != "archived":
        watch.status, watch.status_reason = "archived", "archived by user"
        audit(db, request, "watch.archived", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=watch.id)
        db.commit()
    return watch_out(watch, src)


@router.post("/{watch_id}/checks", response_model=CheckAccepted, status_code=202)
def manual_check(watch_id: uuid.UUID, request: Request, ctx: OrgContext = Depends(require(*MANAGE_WATCHES)),
                 db: Session = Depends(get_session), dispatch: Dispatcher = Depends(get_dispatcher)):
    """Reserve one logical check, then queue it. 409 ``quota_exhausted`` when
    the cycle's checks are used up; 429 when manual checks on this watch are
    too frequent. With an Idempotency-Key, a repeated request replays the
    first response and never reserves twice."""
    now = utcnow()
    watch, src = get_watch(db, ctx.org_id, watch_id)
    if watch.status not in SCHEDULABLE or src.policy_status != "approved":
        raise conflict("watch_not_checkable", f"a {watch.status} watch cannot be checked",
                       {"status": watch.status, "policy_status": src.policy_status})
    state = billing.org_billing_state(db, ctx.org_id, now)
    if not state.checks_allowed:
        # Billing pauses new checks only; reads and data stay available.
        raise conflict("billing_paused", billing.REASON_TEXT.get(state.reason or "", "checks are paused by billing"),
                       {"reason": state.reason,
                        "payment_grace_until": state.grace_until.isoformat() if state.grace_until else None})
    ratelimit.hit(get_settings().manual_check_rate_per_watch, "manual-check", str(watch.id))
    # Named after the idempotency record when there is one: a replay never
    # reaches this handler, and a retry after a 5xx gets a fresh record.
    record = getattr(request.state, "idempotency_record_id", None)
    logical_id = f"manual:{watch.id}:{(record or uuid.uuid4()).hex}"
    reservation = quota.reserve(db, ctx.org_id, logical_id, watch.id, now)
    if reservation is None:
        db.rollback()
        period = quota.current_period(db, ctx.org_id, now)
        used = quota.used(db, ctx.org_id, period)
        cycle = ent.plans.current_cycle(db, ctx.org_id, now)
        # Exhaustion pauses new checks only; reads stay available.
        raise conflict("quota_exhausted", "no logical checks left in this cycle",
                       {"metric": ent.CHECKS, "limit": ent.limit(db, ctx.org_id, ent.CHECKS, now),
                        "current": used, "requested": used + 1, "used": used, "period": period,
                        "next_reset": cycle.end.isoformat()})
    if reservation.status != "reserved":
        raise conflict("duplicate_check", "this logical check was already processed",
                       {"reservation_id": str(reservation.id), "status": reservation.status})
    audit(db, request, "watch.check_requested", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=watch.id,
          details={"logical_check_id": logical_id, "reservation_id": str(reservation.id)})
    db.commit()
    item = WorkItem(source_id=src.id, slot_key=f"manual:{reservation.id}", watch_ids=[watch.id],
                    reservation_ids=[reservation.id])
    try:
        job_id, status = dispatch(item)
    except Exception as exc:
        quota.release(db, reservation)
        audit(db, request, "watch.check_dispatch_failed", actor_user_id=ctx.user_id, org_id=ctx.org_id,
              target=watch.id, details={"reservation_id": str(reservation.id), "error": type(exc).__name__})
        db.commit()
        raise ApiError(503, "dispatch_failed", "the check could not be queued; the reservation was released")
    body = CheckAccepted(job_id=job_id, watch_id=watch.id, logical_check_id=logical_id,
                         reservation_id=reservation.id, status=status)
    return JSONResponse(status_code=202, content=body.model_dump(mode="json"))
