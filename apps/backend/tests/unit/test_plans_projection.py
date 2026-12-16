"""Cycle arithmetic, projected checks and alert thresholds (pure functions)."""

from datetime import datetime, timedelta, timezone

import pytest

from comi_worker import alerts
from comi_worker.plans import Cycle, add_months
from comi_worker.projection import PROJECTED_STATES, Schedule, checks_between, checks_in, cycle_checks, exhaustion_at
from comi_worker.scheduler import SCHEDULABLE

UTC = timezone.utc
H, D = 3600, 86400


def cycle(start: datetime) -> Cycle:
    return Cycle(start, add_months(start), start.strftime("%Y-%m-%d"))


@pytest.mark.parametrize("start,days", [
    (datetime(2027, 2, 1, tzinfo=UTC), 28),
    (datetime(2028, 2, 1, tzinfo=UTC), 29),
    (datetime(2027, 4, 1, tzinfo=UTC), 30),
    (datetime(2027, 1, 1, tzinfo=UTC), 31),
])
def test_monthly_cycle_lengths(start, days):
    assert cycle(start).days == days


def test_add_months_clamps_day():
    assert add_months(datetime(2027, 1, 31, tzinfo=UTC)) == datetime(2027, 2, 28, tzinfo=UTC)
    assert add_months(datetime(2027, 12, 15, tzinfo=UTC)) == datetime(2028, 1, 15, tzinfo=UTC)


def test_spec_example_50_pages_every_6_hours():
    april = cycle(datetime(2027, 4, 1, tzinfo=UTC))  # 30 days
    assert cycle_checks([Schedule(6 * H, 50)], april) == 6000  # "about 6,000 checks in 30 days"
    assert cycle_checks([Schedule(6 * H, 50)], cycle(datetime(2027, 1, 1, tzinfo=UTC))) == 6200


@pytest.mark.parametrize("start,expected", [
    (datetime(2027, 2, 1, tzinfo=UTC), 420),   # 28 days: fits Starter's 450
    (datetime(2027, 4, 1, tzinfo=UTC), 450),   # 30 days: exactly 450
    (datetime(2027, 1, 1, tzinfo=UTC), 465),   # 31 days: exceeds 450 (spec Section 06)
])
def test_15_daily_pages_by_cycle_length(start, expected):
    assert cycle_checks([Schedule(D, 15)], cycle(start)) == expected


def test_checks_in_counts_the_first_check():
    assert checks_in(7 * H, 30 * D) == 103  # ceil(720 / 7)
    assert checks_in(D, 0) == 0


def test_exhaustion_date():
    now = datetime(2027, 4, 1, tzinfo=UTC)
    end = add_months(now)
    daily_10 = [Schedule(D, 10, now)]  # 10 checks at the start of each day
    # 25 units left: day 1 (10), day 2 (20), the 25th check is on day 3 at 00:00.
    assert exhaustion_at(daily_10, now, end, 25) == now + timedelta(days=2)
    assert exhaustion_at(daily_10, now, end, 1000) is None  # lasts the cycle
    assert exhaustion_at(daily_10, now, end, 0) == now
    assert checks_between(daily_10, now, end) == 300


def test_projected_states_match_scheduler():
    assert set(PROJECTED_STATES) == set(SCHEDULABLE)


def test_alert_thresholds_crossed():
    assert alerts.crossed(6, 10, [70, 90, 100]) == []
    assert alerts.crossed(7, 10, [70, 90, 100]) == [70]
    assert alerts.crossed(450, 450, [70, 90, 100]) == [70, 90, 100]
    assert alerts.crossed(5, 0, [70]) == []
