"""Unit economics for the operator console (spec Section 07 "Founder
reporting" and "Operational safeguards").

* Revenue is what customers paid (``billing_invoices``, integer minor
  units, tax excluded). Cost is the resource ledger's estimated cost
  allocated to the organization. Both are USD; invoices in other
  currencies are left out of margins and counted separately.
* Gross margin = revenue - cost; the percentage is undefined (None) with no
  revenue. Payment fees, support and other costs are not included.
* A cost alert fires when an organization's cost in its current cycle
  exceeds ``COMI_COST_ALERT_SHARE_PCT`` of its monthly price (plan plus
  add-ons), once per organization and cycle.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_core.models import CostAllocation, FetchRun, Organization, Outbox, Plan, Subscription
from comi_worker import plans

CENT = Decimal("0.01")
USD_PLACES = Decimal("0.00000001")


def minor_to_usd(minor: int) -> Decimal:
    return (Decimal(minor) / 100).quantize(CENT)


@dataclass(frozen=True)
class Margin:
    revenue_usd: Decimal
    cost_usd: Decimal
    margin_usd: Decimal
    margin_pct: float | None  # None when there is no revenue


def gross_margin(revenue_minor: int, cost_usd: Decimal) -> Margin:
    revenue = minor_to_usd(revenue_minor)
    cost = Decimal(cost_usd).quantize(USD_PLACES)
    margin = (revenue - cost).quantize(USD_PLACES)
    pct = float((margin * 100 / revenue).quantize(Decimal("0.01"), ROUND_HALF_UP)) if revenue > 0 else None
    return Margin(revenue, cost, margin, pct)


def cost_share(cost_usd: Decimal, price_minor: int) -> float | None:
    """Cost as a fraction of the monthly price (None when the price is 0)."""
    if price_minor <= 0:
        return None
    return float((Decimal(cost_usd) / minor_to_usd(price_minor)).quantize(Decimal("0.0001"), ROUND_HALF_UP))


def monthly_price_minor(session: Session, org_id: uuid.UUID, plan: Plan, at: datetime) -> int:
    """Plan price plus the monthly price of every active add-on unit."""
    return plan.price_minor + sum((e.quantity or 0) * a.price_minor
                                  for e, a in plans.active_addons(session, org_id, at))


@dataclass(frozen=True)
class CostAlert:
    org_id: uuid.UUID
    org_name: str
    plan_code: str
    cycle_key: str
    cycle_cost_usd: Decimal
    monthly_price_minor: int
    share: float
    threshold_pct: int


def cycle_costs(session: Session, now: datetime) -> list[tuple[uuid.UUID, str, Subscription, Plan, Decimal]]:
    """(org, name, subscription, plan, cost allocated since the cycle start)
    for every organization with a current subscription."""
    rows = session.execute(
        select(Subscription, Plan, Organization.name)
        .join(Plan, Plan.id == Subscription.plan_id).join(Organization, Organization.id == Subscription.org_id)
        .where(Subscription.current_period_start <= now, Subscription.current_period_end > now)
    ).all()
    out = []
    for sub, plan, name in rows:
        cost = session.execute(
            select(func.coalesce(func.sum(CostAllocation.amount_usd), 0))
            .join(FetchRun, FetchRun.id == CostAllocation.fetch_run_id)
            .where(CostAllocation.org_id == sub.org_id, FetchRun.started_at >= sub.current_period_start)
        ).scalar_one()
        out.append((sub.org_id, name, sub, plan, Decimal(cost)))
    return out


def cost_alerts(session: Session, now: datetime, threshold_pct: int) -> list[CostAlert]:
    alerts = []
    for org_id, name, sub, plan, cost in cycle_costs(session, now):
        price = monthly_price_minor(session, org_id, plan, now)
        share = cost_share(cost, price)
        if share is not None and share * 100 > threshold_pct:
            alerts.append(CostAlert(org_id, name, plan.code, sub.current_period_start.strftime("%Y-%m-%d"),
                                    cost.quantize(USD_PLACES), price, share, threshold_pct))
    return sorted(alerts, key=lambda a: a.share, reverse=True)


def record_cost_alerts(session: Session, now: datetime, threshold_pct: int) -> int:
    """Queue one ``admin.cost_alert`` per organization and cycle."""
    created = 0
    for a in cost_alerts(session, now, threshold_pct):
        created += session.execute(
            insert(Outbox).values(
                id=uuid.uuid4(), topic="admin.cost_alert", dedup_key=f"cost-alert:{a.org_id}:{a.cycle_key}",
                payload={"org_id": str(a.org_id), "plan": a.plan_code, "cycle": a.cycle_key,
                         "cycle_cost_usd": str(a.cycle_cost_usd), "monthly_price_minor": a.monthly_price_minor,
                         "share": a.share, "threshold_pct": a.threshold_pct},
            ).on_conflict_do_nothing(index_elements=["dedup_key"]).returning(Outbox.id)
        ).scalar_one_or_none() is not None
    return created
