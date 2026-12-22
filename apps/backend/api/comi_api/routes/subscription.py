"""Plans catalog, subscription, usage, usage preview and plan changes
(Sections 06 and 07)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from comi_contracts.plans import (
    AddonDetail, AddonHolding, Catalog, CheckoutOut, ChecksMeter, CycleOut, DowngradeOutcomeOut,
    IntervalViolation, Limits, Meter, PageCheck, PlanChangeIn, PlanChangeOut, PlanChangePreviewOut, PlanDetail,
    PlanRef, ProjectionOut, SeatMeter, ShortfallOptions, SubscriptionOut, UsageOut, UsagePreviewIn,
    UsagePreviewOut,
)
from comi_contracts.tenant import MAX_INTERVAL_S, MIN_INTERVAL_S
from comi_core.models import Addon, Plan, PlanChange, QuotaReservation, UsageAlert, Watch, utcnow
from comi_core.settings import get_settings
from comi_worker import guardrails, lifecycle, plans, projection
from comi_worker.projection import PROJECTED_STATES, Schedule, checks_in
from comi_api import entitlements as ent
from comi_api.billing import BillingGateway, get_billing
from comi_api.routes.billing import (
    api_error, billing_info, checkout_response, ensure_on_sale, limit_purchases, lock_subscription, request_key,
)
from comi_worker import billing as billing_domain
from comi_worker.billing import BillingError
from comi_api.deps import (
    ALL_ROLES, MANAGE_TEAM, OWNER, OrgContext, Principal, audit, get_principal, get_session, require,
)
from comi_api.errors import ApiError, not_found

router = APIRouter(prefix="/v1", tags=["plans and usage"])


def _cycle(c: plans.Cycle) -> CycleOut:
    return CycleOut(key=c.key, start=c.start, end=c.end, days=c.days)


def _ref(plan: Plan) -> PlanRef:
    return PlanRef(code=plan.code, version=plan.version, name=plan.name)


def _raise(exc: lifecycle.PlanChangeError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message, exc.details)


# ----------------------------------------------------------------- catalog


@router.get("/plans", response_model=Catalog)
def catalog(_: Principal = Depends(get_principal), db: Session = Depends(get_session)):
    """Latest version of every plan and add-on."""
    def latest(model):
        newest = select(model.code, func.max(model.version).label("v")).group_by(model.code).subquery()
        return db.execute(select(model).join(newest, (model.code == newest.c.code) & (model.version == newest.c.v))
                          ).scalars().all()
    return Catalog(plans=[PlanDetail.model_validate(p) for p in sorted(latest(Plan), key=lambda p: p.price_minor)],
                   addons=[AddonDetail.model_validate(a) for a in sorted(latest(Addon), key=lambda a: a.code)])


# ------------------------------------------------------------ subscription


def _change_out(db: Session, change: PlanChange) -> PlanChangeOut:
    src, dst = db.get(Plan, change.from_plan_id), db.get(Plan, change.to_plan_id)
    assert src is not None and dst is not None
    if change.status == "applied" and change.result:
        result = change.result
    else:  # what would happen if it were applied now
        result = lifecycle.compute_downgrade(
            db, change.org_id, dst, change.effective_at,
            keep_watch_ids=lifecycle._uuids(change.keep_watch_ids),
            keep_member_ids=lifecycle._uuids(change.keep_member_ids), strict=False,
        ).as_dict()
    selection = change.keep_watch_ids is not None or change.keep_member_ids is not None
    return PlanChangeOut(
        id=change.id, status=change.status, from_plan=_ref(src), to_plan=_ref(dst), effective_at=change.effective_at,
        keep_watch_ids=change.keep_watch_ids, keep_member_ids=change.keep_member_ids,
        outcome=DowngradeOutcomeOut(**result), rule=None if selection else lifecycle.DOWNGRADE_RULE,
        created_at=change.created_at, applied_at=change.applied_at,
    )


@router.get("/orgs/{org_id}/subscription", response_model=SubscriptionOut)
def subscription(ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session),
                 billing: BillingGateway = Depends(get_billing)):
    """Plan, status, cycle, add-ons, effective limits and any scheduled change."""
    now = utcnow()
    found = ent.current_subscription(db, ctx.org_id, now)
    if found is None:
        raise not_found("subscription")
    sub, plan = found
    cycle = plans.current_cycle(db, ctx.org_id, now)
    holdings = [
        AddonHolding(entitlement_id=e.id, code=a.code, name=a.name, metric=a.metric, quantity=e.quantity or 0,
                     total_units=int(e.limit_value), price_minor_each=a.price_minor, effective_from=e.effective_from,
                     effective_to=e.effective_to)
        for e, a in plans.active_addons(db, ctx.org_id, now)
    ]
    pending = lifecycle.scheduled_change(db, ctx.org_id)
    return SubscriptionOut(
        plan=PlanDetail.model_validate(plan), status=sub.status, cycle=_cycle(cycle), next_reset=cycle.end,
        grace_until=sub.grace_until, addons=holdings, effective_limits=Limits(**plans.effective_limits(
            db, ctx.org_id, now)),
        pending_change=_change_out(db, pending) if pending else None,
        billing=billing_info(sub, billing, now),
    )


def _target_plan(db: Session, body: PlanChangeIn) -> Plan:
    stmt = select(Plan).where(Plan.code == body.plan_code)
    if body.plan_version is not None:
        stmt = stmt.where(Plan.version == body.plan_version)
    plan = db.execute(stmt.order_by(Plan.version.desc())).scalars().first()
    if plan is None:
        raise ApiError(404, "unknown_plan", f"plan {body.plan_code!r} does not exist")
    return plan


@router.post("/orgs/{org_id}/subscription/plan-change/preview", response_model=PlanChangePreviewOut)
def preview_plan_change(body: PlanChangeIn, ctx: OrgContext = Depends(require(*MANAGE_TEAM)),
                        db: Session = Depends(get_session)):
    """Show what a plan change would keep, pause, slow, suspend or revoke.
    A selection that does not fit is rejected here exactly as on submit."""
    now = utcnow()
    target = _target_plan(db, body)
    found = ent.current_subscription(db, ctx.org_id, now)
    if found is None:
        raise not_found("subscription")
    sub, current = found
    upgrade = lifecycle.is_upgrade(current, target)
    at = None if upgrade else sub.current_period_end
    outcome = None
    if not upgrade:
        try:
            outcome = lifecycle.compute_downgrade(
                db, ctx.org_id, target, sub.current_period_end, keep_watch_ids=body.keep_watch_ids,
                keep_member_ids=body.keep_member_ids, strict=True).as_dict()
        except lifecycle.PlanChangeError as exc:
            raise _raise(exc)
    return PlanChangePreviewOut(
        kind="upgrade" if upgrade else "downgrade", from_plan=_ref(current), to_plan=_ref(target),
        effective_at=at, limits=Limits(**plans.limits_for_plan(db, ctx.org_id, target, at or now)),
        outcome=DowngradeOutcomeOut(**outcome) if outcome else None, rule=lifecycle.DOWNGRADE_RULE,
        grace_days=get_settings().downgrade_grace_days,
    )


@router.post("/orgs/{org_id}/subscription/plan-change", status_code=201,
             responses={201: {"model": PlanChangeOut}, 200: {"model": CheckoutOut}, 202: {"model": CheckoutOut}})
def change_plan(body: PlanChangeIn, request: Request, ctx: OrgContext = Depends(require(OWNER)),
                db: Session = Depends(get_session), billing: BillingGateway = Depends(get_billing)):
    """Owner only. Downgrades are scheduled for the end of the cycle (201),
    with the provider switching the price at the same boundary. Upgrades
    take effect after verified payment: with a live subscription the plan
    changes now with proration (200 ``applied``, or 202 ``action_required``
    with a hosted invoice to pay); otherwise 202 ``redirect`` to hosted
    checkout. 503 when no payment provider is configured."""
    now = utcnow()
    limit_purchases(ctx.org_id)
    target = _target_plan(db, body)
    found = ent.current_subscription(db, ctx.org_id, now)
    if found is None:
        raise not_found("subscription")
    ensure_on_sale(db, target, found[1].id)
    if lifecycle.is_upgrade(found[1], target):
        sub = lock_subscription(db, ctx.org_id)
        try:
            billing_domain.ensure_can_buy(db, sub)
            if billing_domain.has_provider_subscription(sub):
                result = billing.upgrade(db, sub, target, now, request_key(request, ctx.user_id))
            else:
                result = {"status": "redirect", "url": billing.start_checkout(
                    db, ctx.org_id, ctx.user_id, target, [], sub.provider_customer_id)}
        except BillingError as exc:
            raise api_error(exc)
        audit(db, request, "subscription.upgrade_requested", actor_user_id=ctx.user_id, org_id=ctx.org_id,
              target=sub.id, details={"to": f"{target.code}@{target.version}", "result": result["status"]})
        db.commit()
        return checkout_response(result)
    try:
        change, _ = lifecycle.schedule_change(
            db, ctx.org_id, target, now, requested_by=ctx.user_id,
            keep_watch_ids=[str(w) for w in body.keep_watch_ids] if body.keep_watch_ids is not None else None,
            keep_member_ids=[str(m) for m in body.keep_member_ids] if body.keep_member_ids is not None else None,
        )
    except lifecycle.PlanChangeError as exc:
        raise _raise(exc)
    sub = lock_subscription(db, ctx.org_id)
    if billing_domain.has_provider_subscription(sub):
        try:
            billing.schedule_downgrade(db, sub, target)
        except BillingError as exc:
            raise api_error(exc)
    audit(db, request, "subscription.change_scheduled", actor_user_id=ctx.user_id, org_id=ctx.org_id,
          target=change.id, details={"to": f"{target.code}@{target.version}",
                                      "effective_at": change.effective_at.isoformat(),
                                      "selection": change.keep_watch_ids is not None
                                      or change.keep_member_ids is not None,
                                      "provider_schedule": sub.provider_schedule_id})
    db.commit()
    return JSONResponse(status_code=201, content=_change_out(db, change).model_dump(mode="json"))


@router.delete("/orgs/{org_id}/subscription/plan-change", response_model=PlanChangeOut)
def cancel_plan_change(request: Request, ctx: OrgContext = Depends(require(OWNER)),
                       db: Session = Depends(get_session), billing: BillingGateway = Depends(get_billing)):
    try:
        change = lifecycle.cancel_change(db, ctx.org_id)
    except lifecycle.PlanChangeError as exc:
        raise _raise(exc)
    sub = lock_subscription(db, ctx.org_id)
    if sub.provider_schedule_id:
        try:
            billing.cancel_downgrade(db, sub)
        except BillingError as exc:
            raise api_error(exc)
    audit(db, request, "subscription.change_canceled", actor_user_id=ctx.user_id, org_id=ctx.org_id,
          target=change.id)
    db.commit()
    return _change_out(db, change)


# ------------------------------------------------------------------- usage


def _meter(limit: int | None, used: int) -> Meter:
    return Meter(limit=limit, used=used, remaining=None if limit is None else max(0, limit - used))


@router.get("/orgs/{org_id}/usage", response_model=UsageOut)
def usage(ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session)):
    """Seats, pages, competitors, logical checks (committed, reserved,
    remaining), projected exhaustion and the next reset."""
    now = utcnow()
    limits = plans.effective_limits(db, ctx.org_id, now)
    cycle = plans.current_cycle(db, ctx.org_id, now)
    seats = plans.seat_usage(db, ctx.org_id, now)
    by_status = dict(db.execute(
        select(QuotaReservation.status, func.coalesce(func.sum(QuotaReservation.quantity), 0))
        .where(QuotaReservation.org_id == ctx.org_id, QuotaReservation.period == cycle.key,
               QuotaReservation.metric == plans.CHECKS)
        .group_by(QuotaReservation.status)
    ).all())
    committed, reserved = int(by_status.get("committed", 0)), int(by_status.get("reserved", 0))
    used = committed + reserved
    proj = projection.project(db, ctx.org_id, now, cycle=cycle)
    cap = limits[plans.CHECKS]
    alerts = db.execute(
        select(UsageAlert.threshold_pct).where(UsageAlert.org_id == ctx.org_id, UsageAlert.period == cycle.key,
                                               UsageAlert.metric == plans.CHECKS).order_by(UsageAlert.threshold_pct)
    ).scalars().all()
    found = ent.current_subscription(db, ctx.org_id, now)
    seat_meter = _meter(limits[plans.SEATS], seats.used)
    return UsageOut(
        cycle=_cycle(cycle), next_reset=cycle.end, subscription_status=found[0].status if found else None,
        quota_exhausted=cap is None or used >= cap,
        seats=SeatMeter(**seat_meter.model_dump(), members=seats.members, pending_invites=seats.pending_invites),
        active_pages=_meter(limits[plans.ACTIVE_PAGES], plans.active_pages(db, ctx.org_id)),
        competitors=_meter(limits[plans.COMPETITORS], plans.active_competitors(db, ctx.org_id)),
        checks=ChecksMeter(
            limit=cap, committed=committed, reserved=reserved, used=used,
            remaining=None if cap is None else max(0, cap - used),
            percent_used=round(used * 100 / cap, 2) if cap else None,
            projected_cycle_checks=proj.projected, projected_cycle_total=proj.cycle_total,
            projected_exhaustion_at=proj.exhaustion_at, alerts_sent=list(alerts),
        ),
        browser_seconds=_meter(limits[plans.BROWSER_SECONDS], guardrails.browser_seconds_used(db, ctx.org_id, cycle)),
    )


def _proj_out(p: projection.Projection, pages: int) -> ProjectionOut:
    return ProjectionOut(active_pages=pages, current_cycle_checks=p.current_cycle_checks,
                         next_cycle_checks=p.next_cycle_checks, projected_checks=p.projected,
                         remaining_cycle_checks=p.remaining_cycle_checks, projected_exhaustion_at=p.exhaustion_at)


@router.post("/orgs/{org_id}/usage/preview", response_model=UsagePreviewOut)
def usage_preview(body: UsagePreviewIn, ctx: OrgContext = Depends(require(*ALL_ROLES)),
                  db: Session = Depends(get_session)):
    """What-if for proposed watches (``add``) and schedule changes to existing
    watches (``changes``): projected checks per cycle for the actual cycle
    lengths, the shortfall against the allowance, and ways to close it.
    Read only; nothing is created."""
    now = utcnow()
    limits = plans.effective_limits(db, ctx.org_id, now)
    floor = limits[plans.MIN_INTERVAL] or MIN_INTERVAL_S
    ids = [c.watch_id for c in body.changes]
    found = {w.id: w for w in db.execute(
        select(Watch).where(Watch.org_id == ctx.org_id, Watch.id.in_(ids), Watch.status != "archived")
    ).scalars()} if ids else {}
    violations: list[IntervalViolation] = []
    changes: dict[uuid.UUID, int | None] = {}
    pages_delta = sum(a.count for a in body.add)
    for c in body.changes:
        w = found.get(c.watch_id)
        if w is None:
            raise not_found("watch")
        holds_page = w.status not in plans.INACTIVE_WATCH_STATES
        interval = c.interval_seconds or w.interval_seconds
        if c.interval_seconds is not None and c.interval_seconds < floor:
            violations.append(IntervalViolation(watch_id=w.id, requested=c.interval_seconds, minimum=floor))
        if c.status == "paused":
            changes[w.id] = None
            pages_delta -= 1 if holds_page else 0
        elif c.status == "active" and not holds_page:
            changes[w.id] = interval
            pages_delta += 1
        elif w.status in PROJECTED_STATES:
            changes[w.id] = interval
    for i, a in enumerate(body.add):
        if a.interval_seconds < floor:
            violations.append(IntervalViolation(add_index=i, requested=a.interval_seconds, minimum=floor))
    adds = [Schedule(a.interval_seconds, a.count) for a in body.add]
    before = projection.project(db, ctx.org_id, now)
    after = projection.project(db, ctx.org_id, now, add=adds, changes=changes)
    pages_now = plans.active_pages(db, ctx.org_id)
    page_cap = limits[plans.ACTIVE_PAGES]
    pages_req = pages_now + pages_delta
    page_fits = page_cap is not None and pages_req <= page_cap
    options = None
    if after.shortfall > 0:
        packs, price = ent.addon_packs_for(after.shortfall, db)
        options = ShortfallOptions(
            reduce_checks_by=after.shortfall, addon_code=ent.CHECKS_ADDON, addon_packs_needed=packs,
            addon_price_minor=price, **_fewer_checks(db, ctx.org_id, now, after, changes, body, floor),
        )
    return UsagePreviewOut(
        cycle=_cycle(after.cycle), next_cycle=_cycle(after.next_cycle), allowance=after.allowance,
        current=_proj_out(before, pages_now), proposed=_proj_out(after, pages_req), shortfall=after.shortfall,
        fits=after.shortfall == 0 and page_fits and not violations,
        pages=PageCheck(limit=page_cap, current=pages_now, requested=pages_req, fits=page_fits),
        interval_violations=violations, options=options,
    )


def _fewer_checks(db: Session, org_id: uuid.UUID, now: datetime, after: projection.Projection,
                  changes: dict[uuid.UUID, int | None], body: UsagePreviewIn, floor: int) -> dict:
    """How far the proposed watches would have to shrink to fit."""
    if not body.add or after.allowance is None:
        return {"max_new_watches_at_interval": None, "min_interval_to_fit": None}
    base = projection.project(db, org_id, now, changes=changes)
    cycles = (after.cycle, after.next_cycle)
    base_by_cycle = (base.current_cycle_checks, base.next_cycle_checks)
    allowance = after.allowance
    intervals = {a.interval_seconds for a in body.add}
    max_new = None
    if len(intervals) == 1:
        iv = intervals.pop()
        max_new = max(0, min((allowance - b) // checks_in(iv, c.seconds) for b, c in zip(base_by_cycle, cycles)))
    start = max(floor, MIN_INTERVAL_S)
    start = -(-start // 3600) * 3600
    min_fit = None
    for iv in range(start, MAX_INTERVAL_S + 1, 3600):
        if all(b + sum(a.count * checks_in(iv, c.seconds) for a in body.add) <= allowance
               for b, c in zip(base_by_cycle, cycles)):
            min_fit = iv
            break
    return {"max_new_watches_at_interval": max_new, "min_interval_to_fit": min_fit}

