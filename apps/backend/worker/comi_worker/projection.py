"""Projected logical-check usage (Section 06 "Preview projected usage based
on actual cycle length").

A watch checked every I seconds runs at t0, t0+I, t0+2I, ... so a cycle of
L seconds holds ceil(L / I) checks. 50 pages every 6 hours in a 30-day cycle
is 50 x 120 = 6,000 checks; 15 daily pages in a 31-day month is 465, above
Starter's 450.

The full-cycle projection (steady state, used to accept or reject a
schedule) is computed for both the current and the next cycle, and the
larger one is enforced, so a schedule accepted in February is not silently
short in March. The remaining-cycle projection (used for the exhaustion
date) starts from each watch's next due time.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import EllipsisType

from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_core.models import Watch
from comi_worker import plans, quota
from comi_worker.plans import Cycle

# Same states the scheduler plans (comi_worker.scheduler.SCHEDULABLE).
PROJECTED_STATES = ("active", "baseline_pending", "quota_exhausted", "stale", "failed")


@dataclass(frozen=True)
class Schedule:
    interval_s: int
    count: int = 1
    first_at: datetime | None = None  # next due time; None = start of window


def checks_in(interval_s: int, seconds: int) -> int:
    return math.ceil(seconds / interval_s) if seconds > 0 else 0


def cycle_checks(schedules: list[Schedule], cycle: Cycle) -> int:
    return sum(s.count * checks_in(s.interval_s, cycle.seconds) for s in schedules)


def _count_upto(schedules: list[Schedule], start: datetime, t: datetime) -> int:
    """Checks at times in [start, t]."""
    total = 0
    for s in schedules:
        first = max(s.first_at or start, start)
        if t >= first:
            total += s.count * (int((t - first).total_seconds()) // s.interval_s + 1)
    return total


def checks_between(schedules: list[Schedule], start: datetime, end: datetime) -> int:
    """Checks at times in [start, end)."""
    return _count_upto(schedules, start, end - timedelta(microseconds=1)) if end > start else 0


def exhaustion_at(schedules: list[Schedule], now: datetime, end: datetime, remaining: int) -> datetime | None:
    """Time of the check that uses the last remaining unit, or None if the
    allowance lasts until ``end``. ``now`` if nothing remains."""
    if remaining <= 0:
        return now
    if checks_between(schedules, now, end) < remaining:
        return None
    lo, hi = 0, int((end - now).total_seconds())
    while lo < hi:  # smallest offset with remaining checks done
        mid = (lo + hi) // 2
        if _count_upto(schedules, now, now + timedelta(seconds=mid)) >= remaining:
            hi = mid
        else:
            lo = mid + 1
    return now + timedelta(seconds=lo)


def org_schedules(session: Session, org_id: uuid.UUID, now: datetime) -> dict[uuid.UUID, Schedule]:
    rows = session.execute(
        select(Watch.id, Watch.interval_seconds, Watch.next_due_at)
        .where(Watch.org_id == org_id, Watch.status.in_(PROJECTED_STATES))
    ).all()
    return {wid: Schedule(interval, 1, max(due, now)) for wid, interval, due in rows}


@dataclass
class Projection:
    cycle: Cycle
    next_cycle: Cycle
    allowance: int | None
    current_cycle_checks: int
    next_cycle_checks: int
    remaining_cycle_checks: int  # scheduled from now to cycle end
    used: int  # reserved + committed this cycle
    exhaustion_at: datetime | None
    schedules: list[Schedule] = field(repr=False, default_factory=list)

    @property
    def projected(self) -> int:
        """Steady-state checks per cycle, the larger of this and next cycle."""
        return max(self.current_cycle_checks, self.next_cycle_checks)

    @property
    def shortfall(self) -> int:
        if self.allowance is None:
            return self.projected
        return max(0, self.projected - self.allowance)

    @property
    def cycle_total(self) -> int:
        """Used so far plus what is still scheduled this cycle."""
        return self.used + self.remaining_cycle_checks


def project(
    session: Session,
    org_id: uuid.UUID,
    now: datetime,
    *,
    add: list[Schedule] | None = None,
    changes: dict[uuid.UUID, int | None] | None = None,
    allowance: int | None | EllipsisType = ...,  # ... = the org's current limit
    cycle: Cycle | None = None,
) -> Projection:
    """Project usage for the org's current schedules, optionally with new
    watches (``add``) and changes to existing ones (``changes``: watch ID ->
    new interval, or None to leave it out, e.g. paused)."""
    cycle = cycle or plans.current_cycle(session, org_id, now)
    nxt = plans.next_cycle(cycle)
    current = org_schedules(session, org_id, now)
    for wid, interval in (changes or {}).items():
        if interval is None:
            current.pop(wid, None)
        else:
            due = current[wid].first_at if wid in current else now
            current[wid] = Schedule(interval, 1, due)
    schedules = list(current.values()) + [Schedule(s.interval_s, s.count, s.first_at or now) for s in (add or [])]
    if allowance is ...:
        allowance = plans.limit(session, org_id, plans.CHECKS, now)
    used = quota.used(session, org_id, cycle.key)
    remaining_allowance = (allowance or 0) - used
    in_window = now if cycle.start <= now < cycle.end else cycle.start
    return Projection(
        cycle=cycle, next_cycle=nxt, allowance=allowance,
        current_cycle_checks=cycle_checks(schedules, cycle), next_cycle_checks=cycle_checks(schedules, nxt),
        remaining_cycle_checks=checks_between(schedules, in_window, cycle.end), used=used,
        exhaustion_at=exhaustion_at(schedules, in_window, cycle.end, remaining_allowance),
        schedules=schedules,
    )
