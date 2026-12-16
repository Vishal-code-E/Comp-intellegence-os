"""Logical usage: quota reservations and the usage ledger (Sections 06/07).

* Reserve before dispatch; the logical check ID is unique, so retries and
  duplicate jobs cannot reserve or commit twice.
* Successful eligible checks (including 304) commit one unit; service-side
  failures release the reservation.
* Reservation is serialized per organization with a row lock so concurrent
  schedulers cannot overshoot the cap.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_core.models import (
    Entitlement,
    Organization,
    QuotaReservation,
    Subscription,
    UsageLedger,
    utcnow,
)
from comi_worker import alerts

CHECKS = "checks_per_cycle"


def current_period(session: Session, org_id: uuid.UUID, now: datetime) -> str:
    sub = session.execute(
        select(Subscription)
        .where(
            Subscription.org_id == org_id,
            Subscription.current_period_start <= now,
            Subscription.current_period_end > now,
        )
        .order_by(Subscription.current_period_start.desc())
    ).scalars().first()
    if sub is not None:
        return sub.current_period_start.astimezone(timezone.utc).strftime("%Y-%m-%d")
    return now.astimezone(timezone.utc).strftime("%Y-%m")


def limit_for(session: Session, org_id: uuid.UUID, metric: str, now: datetime) -> int | None:
    total = session.execute(
        select(func.sum(Entitlement.limit_value)).where(
            Entitlement.org_id == org_id,
            Entitlement.metric == metric,
            Entitlement.effective_from <= now,
            (Entitlement.effective_to.is_(None)) | (Entitlement.effective_to > now),
        )
    ).scalar()
    return int(total) if total is not None else None


def used(session: Session, org_id: uuid.UUID, period: str, metric: str = CHECKS) -> int:
    return int(
        session.execute(
            select(func.coalesce(func.sum(QuotaReservation.quantity), 0)).where(
                QuotaReservation.org_id == org_id,
                QuotaReservation.period == period,
                QuotaReservation.metric == metric,
                QuotaReservation.status.in_(("reserved", "committed")),
            )
        ).scalar_one()
    )


def reserve(
    session: Session,
    org_id: uuid.UUID,
    logical_check_id: str,
    watch_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> QuotaReservation | None:
    """Return the reservation (new or existing for this logical check), or
    None when the quota is exhausted or no entitlement exists."""
    now = now or utcnow()
    existing = session.execute(
        select(QuotaReservation).where(QuotaReservation.logical_check_id == logical_check_id)
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    # Serialize reservations per org.
    session.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())
    limit = limit_for(session, org_id, CHECKS, now)
    period = current_period(session, org_id, now)
    in_use = used(session, org_id, period)
    if limit is None or in_use + 1 > limit:
        return None
    stmt = (
        insert(QuotaReservation)
        .values(
            id=uuid.uuid4(), org_id=org_id, period=period, logical_check_id=logical_check_id,
            watch_id=watch_id, metric=CHECKS, quantity=1, status="reserved",
        )
        .on_conflict_do_nothing(index_elements=["logical_check_id"])
        .returning(QuotaReservation.id)
    )
    if session.execute(stmt).scalar_one_or_none() is not None:
        # 70/90/100% alerts, once per cycle, in this transaction.
        alerts.evaluate(session, org_id, period, in_use + 1, limit, CHECKS)
    return session.execute(
        select(QuotaReservation).where(QuotaReservation.logical_check_id == logical_check_id)
    ).scalar_one()


def commit(session: Session, reservation: QuotaReservation, fetch_run_id: uuid.UUID | None) -> bool:
    """Commit once. Returns False if it was already committed or released."""
    locked = session.execute(
        select(QuotaReservation).where(QuotaReservation.id == reservation.id).with_for_update()
    ).scalar_one()
    if locked.status != "reserved":
        return False
    locked.status = "committed"
    locked.fetch_run_id = fetch_run_id
    locked.updated_at = utcnow()
    session.execute(
        insert(UsageLedger)
        .values(
            id=uuid.uuid4(), org_id=locked.org_id, period=locked.period, metric=locked.metric,
            quantity=locked.quantity, logical_check_id=locked.logical_check_id,
            reservation_id=locked.id, idempotency_key=f"commit:{locked.logical_check_id}",
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
    )
    return True


def release(session: Session, reservation: QuotaReservation) -> bool:
    locked = session.execute(
        select(QuotaReservation).where(QuotaReservation.id == reservation.id).with_for_update()
    ).scalar_one()
    if locked.status != "reserved":
        return False
    locked.status = "released"
    locked.updated_at = utcnow()
    return True


def reconcile_stuck(session: Session, older_than: timedelta = timedelta(hours=1)) -> int:
    """Release reservations left 'reserved' by crashed workers."""
    cutoff = utcnow() - older_than
    stuck = session.execute(
        select(QuotaReservation).where(
            QuotaReservation.status == "reserved", QuotaReservation.created_at < cutoff
        ).with_for_update(skip_locked=True)
    ).scalars().all()
    for res in stuck:
        res.status = "released"
        res.updated_at = utcnow()
    return len(stuck)
