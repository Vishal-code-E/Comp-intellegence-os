"""Entitlement enforcement for the API (Section 06).

Limits, cycles and projections live in ``comi_worker.plans`` and
``comi_worker.projection`` so the scheduler, the renewal job and the API
agree. This module turns them into HTTP answers: every limit conflict is a
409 whose ``details`` carry ``metric``, ``limit``, ``current`` and
``requested``. Callers hold the org row lock (``deps.lock_org``) around
check-then-create so concurrent requests cannot overshoot a cap.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from comi_core.settings import get_settings
from comi_worker import plans, projection
from comi_worker.plans import (  # noqa: F401  (re-exported for routes)
    ACTIVE_PAGES, BROWSER_SECONDS, CHECKS, COMPETITORS, MIN_INTERVAL, SEATS, SeatUsage, active_competitors,
    active_pages, effective_limits, seat_usage,
)
from comi_api.errors import ApiError, conflict

CHECKS_ADDON = "checks_1000"


def limit(db: Session, org_id: uuid.UUID, metric: str, now: datetime) -> int | None:
    return plans.limit(db, org_id, metric, now)


def all_limits(db: Session, org_id: uuid.UUID, now: datetime) -> dict[str, int | None]:
    return effective_limits(db, org_id, now)


def ensure(db: Session, org_id: uuid.UUID, metric: str, current: int, now: datetime, adding: int = 1) -> None:
    """409 ``<metric>_limit_reached`` when ``current + adding`` exceeds the
    effective limit. No entitlement row means no allowance."""
    cap = limit(db, org_id, metric, now)
    if cap is None or current + adding > cap:
        raise conflict(f"{metric}_limit_reached", f"plan limit reached for {metric.replace('_', ' ')}",
                       {"metric": metric, "limit": cap, "current": current, "requested": current + adding})


def ensure_interval(db: Session, org_id: uuid.UUID, interval_s: int, now: datetime) -> None:
    floor = plans.min_interval(db, org_id, now)
    if floor is not None and interval_s < floor:
        raise conflict("interval_below_plan_minimum", f"the plan's minimum interval is {floor} seconds",
                       {"metric": MIN_INTERVAL, "limit": floor, "current": floor, "requested": interval_s})


def default_interval(db: Session, org_id: uuid.UUID, now: datetime) -> int:
    return plans.min_interval(db, org_id, now) or 86400


def addon_packs_for(shortfall: int, db: Session) -> tuple[int, int | None]:
    """(packs of 1,000 checks needed, total price in minor units)."""
    addon = plans.latest_addon(db, CHECKS_ADDON)
    if shortfall <= 0 or addon is None:
        return 0, 0 if addon else None
    packs = math.ceil(shortfall / addon.units)
    return packs, packs * addon.price_minor


def ensure_projection(db: Session, org_id: uuid.UUID, now: datetime, *,
                      add: list[projection.Schedule] | None = None,
                      changes: dict[uuid.UUID, int | None] | None = None) -> projection.Projection:
    """Reject a schedule whose steady-state checks per cycle (the larger of
    the current and next cycle) exceed the allowance. Never silently accepted:
    the caller must schedule fewer checks or add a checks add-on."""
    after = projection.project(db, org_id, now, add=add, changes=changes)
    if after.shortfall > 0:
        before = projection.project(db, org_id, now)
        packs, price = addon_packs_for(after.shortfall, db)
        raise conflict("projected_checks_exceed_allowance",
                       "this schedule needs more logical checks per cycle than the plan allows; "
                       "use a longer interval, fewer pages, or a checks add-on",
                       {"metric": CHECKS, "limit": after.allowance, "current": before.projected,
                        "requested": after.projected, "shortfall": after.shortfall,
                        "cycle_days": after.cycle.days, "next_cycle_days": after.next_cycle.days,
                        "addon": {"code": CHECKS_ADDON, "packs_needed": packs, "price_minor": price}})
    return after


def provision_default_plan(db: Session, org_id: uuid.UUID, now: datetime):
    """Give a new organization the latest default plan version as a trial.
    The billing integration replaces this with verified subscriptions."""
    settings = get_settings()
    plan = plans.latest_plan(db, settings.default_plan_code)
    if plan is None:
        raise ApiError(503, "plan_missing", f"plan {settings.default_plan_code!r} is not seeded")
    return plans.provision(db, org_id, plan, now, plans.trial_end(now, settings.trial_days), status="trialing")


def current_subscription(db: Session, org_id: uuid.UUID, now: datetime):
    return plans.current_subscription(db, org_id, now) or plans.latest_subscription(db, org_id)
