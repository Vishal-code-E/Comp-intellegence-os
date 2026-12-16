"""Browser-rendering and per-source cost guardrails (Sections 06 and 07).

Browser rendering is not built yet. These checks are the gate the browser
queue must pass before rendering: a finite per-org browser-seconds ceiling
per cycle (from the plan plus add-ons; no plan is unlimited) and a
per-source daily cost cap. They are deliberately strict: no entitlement
means no rendering.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from comi_core.models import FetchRun, PublicSource, QuotaReservation
from comi_core.settings import get_settings
from comi_worker import plans


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str | None = None


def browser_seconds_used(session: Session, org_id: uuid.UUID, cycle: plans.Cycle) -> int:
    """Browser seconds of runs that served this org in the cycle. A shared
    run counts in full for each org it served (conservative)."""
    ms = session.execute(
        select(func.coalesce(func.sum(FetchRun.browser_ms), 0))
        .join(QuotaReservation, QuotaReservation.fetch_run_id == FetchRun.id)
        .where(QuotaReservation.org_id == org_id, QuotaReservation.period == cycle.key,
               QuotaReservation.status == "committed")
    ).scalar_one()
    return int(ms) // 1000


def source_cost_today_minor(session: Session, source_id: uuid.UUID, now: datetime) -> Decimal:
    day = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    usd = session.execute(
        select(func.coalesce(func.sum(FetchRun.estimated_cost_usd), 0))
        .where(FetchRun.source_id == source_id, FetchRun.started_at >= day)
    ).scalar_one()
    return Decimal(usd) * 100


def source_cap_minor(source: PublicSource) -> int:
    cap = source.cost_cap_minor_per_day
    return get_settings().source_daily_cost_cap_minor if cap is None else cap


def check_browser_render(session: Session, org_id: uuid.UUID, source: PublicSource, estimated_seconds: int,
                         now: datetime) -> Decision:
    allowance = plans.limit(session, org_id, plans.BROWSER_SECONDS, now)
    if not allowance:
        return Decision(False, "no_browser_allowance")
    cycle = plans.current_cycle(session, org_id, now)
    if browser_seconds_used(session, org_id, cycle) + estimated_seconds > allowance:
        return Decision(False, "browser_seconds_exhausted")
    if source_cost_today_minor(session, source.id, now) >= source_cap_minor(source):
        return Decision(False, "source_cost_cap_reached")
    return Decision(True)
