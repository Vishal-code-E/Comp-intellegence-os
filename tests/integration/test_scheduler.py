"""Shared collection, quotas and cost allocation acceptance tests."""

import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from comi_core import db
from comi_core.models import CostAllocation, Delivery, FetchRun, QuotaReservation, UsageLedger, Watch
from comi_worker import quota
from comi_worker.pipeline import register_source
from comi_worker.scheduler import execute, plan_due

from .helpers import control, make_org, make_watch, stats


def count(session, model, *where):
    return session.execute(select(func.count()).select_from(model).where(*where)).scalar_one()


def test_same_url_100_tenants_one_fetch_cost_allocated_once(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    orgs = [make_org(session, f"org{i}") for i in range(100)]
    for org in orgs:
        make_watch(session, org, src)
    session.commit()

    plan = plan_due(session)
    assert len(plan.items) == 1 and len(plan.items[0].watch_ids) == 100
    outcome = execute(session, plan.items[0], fetcher, robots, evidence)
    assert outcome.status == "succeeded"
    assert stats(fixture_server)["/acme/pricing"] == 1
    assert count(session, FetchRun) == 1
    assert count(session, UsageLedger) == 100
    assert count(session, QuotaReservation, QuotaReservation.status == "committed") == 100

    run = session.get(FetchRun, outcome.run_id)
    allocated = session.execute(select(func.sum(CostAllocation.amount_usd))).scalar_one()
    assert allocated == run.estimated_cost_usd
    per_org = count(session, CostAllocation, CostAllocation.org_id.is_not(None))
    assert per_org == 100

    # Executing the same work item again (duplicate job) does not fetch or count again
    execute(session, plan.items[0], fetcher, robots, evidence)
    assert stats(fixture_server)["/acme/pricing"] == 1
    assert count(session, UsageLedger) == 100
    assert session.execute(select(func.sum(CostAllocation.amount_usd))).scalar_one() == allocated


def test_same_logical_id_commits_once(session, fixture_server):
    org = make_org(session)
    r1 = quota.reserve(session, org.id, "watch-x:1")
    r2 = quota.reserve(session, org.id, "watch-x:1")
    assert r1.id == r2.id
    assert quota.commit(session, r1, None) is True
    assert quota.commit(session, r2, None) is False
    session.commit()
    assert count(session, UsageLedger) == 1


def test_quota_exhaustion_pauses_new_checks(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    org = make_org(session, checks=1)
    w = make_watch(session, org, src, interval=3600)
    session.commit()
    plan = plan_due(session)
    execute(session, plan.items[0], fetcher, robots, evidence)

    later = datetime.now(timezone.utc) + timedelta(hours=2)
    plan2 = plan_due(session, now=later)
    assert plan2.items == [] and plan2.quota_denied == [w.id]
    session.refresh(w)
    assert w.status == "quota_exhausted"
    assert stats(fixture_server)["/acme/pricing"] == 1


def test_service_failure_releases_reservation(session, fixture_server, fetcher, robots, evidence):
    control(fixture_server, flaky=100)
    src = register_source(session, f"{fixture_server.base_url}/flaky/pricing", robots)
    org = make_org(session, checks=5)
    make_watch(session, org, src)
    session.commit()
    plan = plan_due(session)
    outcome = execute(session, plan.items[0], fetcher, robots, evidence)
    assert outcome.status == "failed"
    assert count(session, QuotaReservation, QuotaReservation.status == "released") == 1
    assert count(session, UsageLedger) == 0
    # failed run cost is visible as unallocated overhead
    assert count(session, CostAllocation, CostAllocation.org_id.is_(None)) == 1


def test_concurrent_reservations_respect_cap(session, migrated_engine):
    org = make_org(session, checks=5)
    session.commit()
    results = []

    def worker(i):
        with db.session_scope() as s:
            results.append(quota.reserve(s, org.id, f"concurrent:{i}") is not None)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 5
    assert count(session, QuotaReservation) == 5


def test_only_served_watches_receive_events(session, fixture_server, fetcher, robots, evidence):
    """A slower watch is not delivered events from a faster watch's check."""
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    fast_org, slow_org = make_org(session, "fast"), make_org(session, "slow")
    fast = make_watch(session, fast_org, src, interval=6 * 3600)
    slow = make_watch(session, slow_org, src, interval=24 * 3600)
    session.commit()
    t0 = datetime.now(timezone.utc)
    execute(session, plan_due(session, now=t0).items[0], fetcher, robots, evidence)  # baseline, both served

    control(fixture_server, scenario="acme", version="v2")
    for hours in (6, 12):  # only the fast watch is due; change seen twice -> confirmed
        plan = plan_due(session, now=t0 + timedelta(hours=hours))
        assert plan.items[0].watch_ids == [fast.id]
        execute(session, plan.items[0], fetcher, robots, evidence)
    assert count(session, Delivery, Delivery.watch_id == fast.id) == 1
    assert count(session, Delivery, Delivery.watch_id == slow.id) == 0

    plan = plan_due(session, now=t0 + timedelta(hours=24))
    assert set(plan.items[0].watch_ids) == {fast.id, slow.id}
    execute(session, plan.items[0], fetcher, robots, evidence)
    assert count(session, Delivery, Delivery.watch_id == slow.id) == 1
    assert count(session, Delivery, Delivery.watch_id == fast.id) == 1
