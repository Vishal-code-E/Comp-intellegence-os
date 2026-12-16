"""Plans, entitlements and billing cycles (Section 06).

* Plans and add-ons are versioned rows (``plans``, ``addons``), independent
  of payment-provider price IDs (mapped separately in ``provider_prices``).
  A subscription points at one plan version.
* The effective limit of a metric is the sum of the organization's active
  entitlement rows: the plan rows plus one row per add-on purchase. The
  minimum interval is a speed ceiling, so the most permissive active row
  wins instead of a sum.
* A cycle is the subscription's current period (28-31 days for monthly
  billing). Without a subscription the calendar month is used.
"""

from __future__ import annotations

import calendar
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from comi_core.models import (
    Addon, Competitor, Entitlement, Invitation, Membership, Plan, Subscription, Watch,
)
from comi_worker import quota

SEATS = "seats"
COMPETITORS = "competitors"
ACTIVE_PAGES = "active_pages"
CHECKS = quota.CHECKS
MIN_INTERVAL = "min_interval_seconds"
BROWSER_SECONDS = "browser_seconds_per_cycle"
ADDITIVE_METRICS = (SEATS, COMPETITORS, ACTIVE_PAGES, CHECKS, BROWSER_SECONDS)
PLAN_METRICS = (*ADDITIVE_METRICS, MIN_INTERVAL)

# Watches in these states do not occupy an active page slot.
INACTIVE_WATCH_STATES = ("paused", "archived")


# --------------------------------------------------------------- cycles


@dataclass(frozen=True)
class Cycle:
    start: datetime
    end: datetime
    key: str  # same value as comi_worker.quota.current_period

    @property
    def seconds(self) -> int:
        return int((self.end - self.start).total_seconds())

    @property
    def days(self) -> float:
        return round(self.seconds / 86400, 4)


def add_months(dt: datetime, months: int = 1) -> datetime:
    """Calendar month arithmetic, clamping the day (Jan 31 -> Feb 28/29)."""
    month = dt.month - 1 + months
    year = dt.year + month // 12
    month = month % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _key(start: datetime) -> str:
    return start.astimezone(timezone.utc).strftime("%Y-%m-%d")


def current_subscription(session: Session, org_id: uuid.UUID, at: datetime) -> tuple[Subscription, Plan] | None:
    row = session.execute(
        select(Subscription, Plan).join(Plan, Plan.id == Subscription.plan_id)
        .where(Subscription.org_id == org_id, Subscription.current_period_start <= at,
               Subscription.current_period_end > at)
        .order_by(Subscription.current_period_start.desc())
    ).first()
    return (row[0], row[1]) if row else None


def latest_subscription(session: Session, org_id: uuid.UUID) -> tuple[Subscription, Plan] | None:
    row = session.execute(
        select(Subscription, Plan).join(Plan, Plan.id == Subscription.plan_id)
        .where(Subscription.org_id == org_id).order_by(Subscription.current_period_start.desc())
    ).first()
    return (row[0], row[1]) if row else None


def current_cycle(session: Session, org_id: uuid.UUID, at: datetime) -> Cycle:
    found = current_subscription(session, org_id, at)
    if found is not None:
        sub = found[0]
        return Cycle(sub.current_period_start, sub.current_period_end, _key(sub.current_period_start))
    start = at.astimezone(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return Cycle(start, add_months(start, 1), start.strftime("%Y-%m"))


def next_cycle(cycle: Cycle) -> Cycle:
    return Cycle(cycle.end, add_months(cycle.end, 1), _key(cycle.end))


# ---------------------------------------------------------------- limits


def _active(at: datetime):
    return (Entitlement.effective_from <= at) & ((Entitlement.effective_to.is_(None)) | (Entitlement.effective_to > at))


def min_interval(session: Session, org_id: uuid.UUID, at: datetime) -> int | None:
    value = session.execute(
        select(func.min(Entitlement.limit_value))
        .where(Entitlement.org_id == org_id, Entitlement.metric == MIN_INTERVAL, _active(at))
    ).scalar()
    return int(value) if value is not None else None


def effective_limits(session: Session, org_id: uuid.UUID, at: datetime) -> dict[str, int | None]:
    """Plan plus add-ons for every metric. None means no entitlement (no allowance)."""
    out: dict[str, int | None] = {m: quota.limit_for(session, org_id, m, at) for m in ADDITIVE_METRICS}
    out[MIN_INTERVAL] = min_interval(session, org_id, at)
    return out


def limit(session: Session, org_id: uuid.UUID, metric: str, at: datetime) -> int | None:
    if metric == MIN_INTERVAL:
        return min_interval(session, org_id, at)
    return quota.limit_for(session, org_id, metric, at)


def plan_values(plan: Plan) -> dict[str, int]:
    return {m: int(getattr(plan, m)) for m in PLAN_METRICS}


def limits_for_plan(session: Session, org_id: uuid.UUID, plan: Plan, at: datetime) -> dict[str, int | None]:
    """What the limits would be on ``plan``, keeping the org's add-ons active at ``at``."""
    out: dict[str, int | None] = dict(plan_values(plan))
    for ent, _addon in active_addons(session, org_id, at):
        if ent.metric in ADDITIVE_METRICS:
            out[ent.metric] = (out.get(ent.metric) or 0) + int(ent.limit_value)
    return out


# ------------------------------------------------------------------ usage


@dataclass
class SeatUsage:
    members: int
    pending_invites: int

    @property
    def used(self) -> int:
        return self.members + self.pending_invites


def seat_usage(session: Session, org_id: uuid.UUID, at: datetime) -> SeatUsage:
    """Active memberships (Owner included) plus pending unexpired invites."""
    members = session.execute(
        select(func.count()).select_from(Membership)
        .where(Membership.org_id == org_id, Membership.status == "active")
    ).scalar_one()
    pending = session.execute(
        select(func.count()).select_from(Invitation)
        .where(Invitation.org_id == org_id, Invitation.status == "pending", Invitation.expires_at > at)
    ).scalar_one()
    return SeatUsage(members=members, pending_invites=pending)


def active_competitors(session: Session, org_id: uuid.UUID) -> int:
    return session.execute(
        select(func.count()).select_from(Competitor)
        .where(Competitor.org_id == org_id, Competitor.status == "active")
    ).scalar_one()


def active_pages(session: Session, org_id: uuid.UUID) -> int:
    return session.execute(
        select(func.count()).select_from(Watch)
        .where(Watch.org_id == org_id, Watch.status.not_in(INACTIVE_WATCH_STATES))
    ).scalar_one()


# --------------------------------------------------------- provisioning


def latest_plan(session: Session, code: str) -> Plan | None:
    return session.execute(select(Plan).where(Plan.code == code).order_by(Plan.version.desc())).scalars().first()


def latest_addon(session: Session, code: str) -> Addon | None:
    return session.execute(select(Addon).where(Addon.code == code).order_by(Addon.version.desc())).scalars().first()


def _insert_plan_rows(session: Session, org_id: uuid.UUID, sub: Subscription, plan: Plan, at: datetime) -> None:
    for metric, value in plan_values(plan).items():
        session.add(Entitlement(org_id=org_id, subscription_id=sub.id, metric=metric, limit_value=value,
                                source="plan", effective_from=at))


def provision(session: Session, org_id: uuid.UUID, plan: Plan, start: datetime, end: datetime,
              status: str = "trialing") -> Subscription:
    sub = Subscription(org_id=org_id, plan_id=plan.id, status=status, current_period_start=start,
                       current_period_end=end)
    session.add(sub)
    session.flush()
    _insert_plan_rows(session, org_id, sub, plan, start)
    session.flush()
    return sub


def switch_plan(session: Session, sub: Subscription, plan: Plan, at: datetime) -> None:
    """End the current plan rows at ``at`` and start the new plan's rows.
    History is kept: rows are end-dated, never updated in place."""
    session.execute(
        update(Entitlement)
        .where(Entitlement.org_id == sub.org_id, Entitlement.source == "plan", Entitlement.effective_to.is_(None))
        .values(effective_to=at)
    )
    sub.plan_id = plan.id
    _insert_plan_rows(session, sub.org_id, sub, plan, at)
    session.flush()


def grant_addon(session: Session, org_id: uuid.UUID, code: str, quantity: int, at: datetime,
                subscription_id: uuid.UUID | None = None) -> Entitlement:
    """Record an add-on purchase as its own entitlement row (called by the
    billing integration after verified payment)."""
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    addon = latest_addon(session, code)
    if addon is None:
        raise ValueError(f"unknown add-on {code!r}")
    ent = Entitlement(org_id=org_id, subscription_id=subscription_id, metric=addon.metric,
                      limit_value=addon.units * quantity, source="addon", addon_id=addon.id,
                      quantity=quantity, effective_from=at)
    session.add(ent)
    session.flush()
    return ent


def end_addon(session: Session, entitlement_id: uuid.UUID, at: datetime) -> None:
    session.execute(update(Entitlement).where(Entitlement.id == entitlement_id, Entitlement.source == "addon")
                    .values(effective_to=at))


def active_addons(session: Session, org_id: uuid.UUID, at: datetime) -> list[tuple[Entitlement, Addon]]:
    rows = session.execute(
        select(Entitlement, Addon).join(Addon, Addon.id == Entitlement.addon_id)
        .where(Entitlement.org_id == org_id, Entitlement.source == "addon", _active(at))
        .order_by(Entitlement.effective_from, Entitlement.id)
    ).all()
    return [(r[0], r[1]) for r in rows]


def trial_end(start: datetime, days: int) -> datetime:
    return start + timedelta(days=days)
