"""Step 2: plans, entitlements, quotas, usage, alerts and downgrades."""

from __future__ import annotations

import math
import threading
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update

from comi_api.billing import get_billing
from comi_api.main import app
from comi_core import db as core_db
from comi_core.db import session_scope
from comi_core.models import (
    Competitor, Entitlement, FetchRun, Invitation, Membership, Outbox, PlanChange, PublicSource, QuotaReservation,
    Subscription, UsageAlert, UsageLedger, User, Watch, utcnow,
)
from comi_worker import guardrails, lifecycle, plans, quota
from comi_worker.celery_app import reconcile_reservations
from comi_worker.pipeline import register_source
from comi_worker.scheduler import execute, plan_due

from .api_helpers import add_member, create_org, new_client, register, set_limit
from .helpers import control

H, D = 3600, 86400

SPEC = {  # Section 06
    "starter": dict(price_minor=1900, seats=1, competitors=3, active_pages=15, checks_per_cycle=450,
                    min_interval_seconds=86400, history_days=90, weekly_digest=True, csv_export=False,
                    white_label=False),
    "growth": dict(price_minor=4900, seats=5, competitors=10, active_pages=50, checks_per_cycle=3000,
                   min_interval_seconds=21600, history_days=365, weekly_digest=True, csv_export=True,
                   white_label=False),
    "business": dict(price_minor=9900, seats=15, competitors=25, active_pages=150, checks_per_cycle=9000,
                     min_interval_seconds=21600, history_days=730, weekly_digest=True, csv_export=True,
                     white_label=False),
    "agency": dict(price_minor=19900, seats=30, competitors=50, active_pages=300, checks_per_cycle=18000,
                   min_interval_seconds=21600, history_days=730, weekly_digest=True, csv_export=True,
                   white_label=True),
}
LIMIT_KEYS = ("seats", "competitors", "active_pages", "checks_per_cycle", "min_interval_seconds")


def count(model, *where) -> int:
    with session_scope() as db:
        return db.execute(select(func.count()).select_from(model).where(*where)).scalar_one()


def put_on_plan(org_id: str, code: str) -> None:
    with session_scope() as db:
        plan = plans.latest_plan(db, code)
        lifecycle.apply_now(db, uuid.UUID(org_id), plan, utcnow())


def set_period(org_id: str, start: datetime, end: datetime) -> None:
    with session_scope() as db:
        db.execute(update(Subscription).where(Subscription.org_id == uuid.UUID(org_id))
                   .values(current_period_start=start, current_period_end=end))


def seed_watches(org_id: str, n: int, interval: int = D, *, status: str = "active") -> list[str]:
    """Approved watches on distinct sources, oldest first (no network)."""
    now = utcnow()
    ids = []
    with session_scope() as db:
        comp = Competitor(org_id=uuid.UUID(org_id), name=f"Seed {uuid.uuid4().hex[:6]}")
        db.add(comp)
        db.flush()
        for i in range(n):
            tag = uuid.uuid4().hex
            src = PublicSource(source_key=tag, canonical_url=f"https://seed.example/{tag}", host="seed.example",
                               extractor_version="test", policy_status="approved")
            db.add(src)
            db.flush()
            w = Watch(org_id=comp.org_id, competitor_id=comp.id, source_id=src.id, interval_seconds=interval,
                      status=status, next_due_at=now, created_at=now - timedelta(days=30) + timedelta(minutes=i))
            db.add(w)
            db.flush()
            ids.append(str(w.id))
    return ids


def new_competitor(user, org_id: str) -> str:
    r = user.post(f"/v1/orgs/{org_id}/competitors", json={"name": f"C {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ------------------------------------------------------------- catalog


def test_catalog_matches_spec(api):
    owner = register()
    body = owner.get("/v1/plans").json()
    got = {p["code"]: p for p in body["plans"]}
    assert list(got) == ["starter", "growth", "business", "agency"]  # by price
    for code, expected in SPEC.items():
        assert {k: got[code][k] for k in expected} == expected
        assert got[code]["currency"] == "USD" and got[code]["browser_seconds_per_cycle"] > 0
    addons = {a["code"]: a for a in body["addons"]}
    assert {c: (a["metric"], a["units"], a["price_minor"]) for c, a in addons.items()} == {
        "checks_1000": ("checks_per_cycle", 1000, 500),
        "extra_seat": ("seats", 1, 300),
        "page_slots_25": ("active_pages", 25, 900),
    }
    assert new_client().get("/v1/plans").status_code == 401


@pytest.mark.parametrize("code", list(SPEC))
def test_each_plan_limits_are_enforced(api, fixture_server, code):
    spec = SPEC[code]
    owner = register()
    org_id = create_org(owner)
    put_on_plan(org_id, code)
    sub = owner.get(f"/v1/orgs/{org_id}/subscription").json()
    assert sub["plan"]["code"] == code
    assert {k: sub["effective_limits"][k] for k in LIMIT_KEYS} == {k: spec[k] for k in LIMIT_KEYS}

    # Seats: the Owner counts; pending invites reserve seats.
    for i in range(spec["seats"] - 1):
        r = owner.post(f"/v1/orgs/{org_id}/invites", json={"email": f"s{i}-{org_id[:6]}@example.com",
                                                          "role": "viewer"})
        assert r.status_code == 201, r.text
    r = owner.post(f"/v1/orgs/{org_id}/invites", json={"email": f"over-{org_id[:6]}@example.com", "role": "viewer"})
    assert r.status_code == 409 and r.json()["code"] == "seats_limit_reached"
    assert r.json()["details"] == {"metric": "seats", "limit": spec["seats"], "current": spec["seats"],
                                   "requested": spec["seats"] + 1}

    # Competitors.
    comps = [new_competitor(owner, org_id) for _ in range(spec["competitors"])]
    r = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "one too many"})
    assert r.status_code == 409 and r.json()["details"] == {
        "metric": "competitors", "limit": spec["competitors"], "current": spec["competitors"],
        "requested": spec["competitors"] + 1}

    # Minimum interval.
    url = f"{fixture_server.base_url}/acme/pricing"
    too_fast = spec["min_interval_seconds"] - H
    r = owner.post(f"/v1/orgs/{org_id}/watches", json={"competitor_id": comps[0], "url": url,
                                                       "interval_seconds": too_fast})
    assert r.status_code == 409 and r.json()["code"] == "interval_below_plan_minimum"
    assert r.json()["details"]["limit"] == spec["min_interval_seconds"]
    assert r.json()["details"]["requested"] == too_fast
    r = owner.post(f"/v1/orgs/{org_id}/watches", json={"competitor_id": comps[0], "url": url})
    assert r.status_code == 201 and r.json()["interval_seconds"] == spec["min_interval_seconds"]


def test_active_page_limit_structured_409_on_create_and_resume(api, fixture_server):
    owner = register()
    org_id = create_org(owner)  # starter: 15 pages, daily
    set_limit(org_id, "checks_per_cycle", 10_000)  # isolate the page limit from projected checks
    comp = new_competitor(owner, org_id)
    seeded = seed_watches(org_id, 14)
    url = f"{fixture_server.base_url}/acme/pricing"
    r = owner.post(f"/v1/orgs/{org_id}/watches", json={"competitor_id": comp, "url": url})
    assert r.status_code == 201, r.text
    wid = r.json()["id"]
    r = owner.post(f"/v1/orgs/{org_id}/watches", json={"competitor_id": comp,
                                                       "url": f"{fixture_server.base_url}/jsonld/pricing"})
    assert r.status_code == 409 and r.json()["details"] == {
        "metric": "active_pages", "limit": 15, "current": 15, "requested": 16}
    assert owner.patch(f"/v1/orgs/{org_id}/watches/{seeded[0]}", json={"status": "paused"}).status_code == 200
    assert owner.patch(f"/v1/orgs/{org_id}/watches/{wid}", json={"status": "paused"}).status_code == 200
    seed_watches(org_id, 2)  # 15 active again
    r = owner.patch(f"/v1/orgs/{org_id}/watches/{wid}", json={"status": "active"})
    assert r.status_code == 409 and r.json()["code"] == "active_pages_limit_reached"
    assert r.json()["details"] == {"metric": "active_pages", "limit": 15, "current": 15, "requested": 16}


# ---------------------------------------------------- cycles & projection


@pytest.mark.parametrize("days", [28, 30, 31])
def test_projection_uses_actual_cycle_length(api, days):
    owner = register()
    org_id = create_org(owner)
    start = utcnow() - timedelta(days=1)
    set_period(org_id, start, start + timedelta(days=days))
    body = owner.post(f"/v1/orgs/{org_id}/usage/preview",
                      json={"add": [{"interval_seconds": D, "count": 15}]}).json()
    assert body["cycle"]["days"] == days
    assert body["proposed"]["current_cycle_checks"] == 15 * days
    nxt = round(body["next_cycle"]["days"])
    assert body["proposed"]["next_cycle_checks"] == 15 * nxt
    assert body["proposed"]["projected_checks"] == 15 * max(days, nxt)
    assert body["shortfall"] == max(0, 15 * max(days, nxt) - 450)
    assert body["fits"] is (body["shortfall"] == 0)
    usage = owner.get(f"/v1/orgs/{org_id}/usage").json()
    assert usage["cycle"]["days"] == days and usage["next_reset"] == body["cycle"]["end"]


def test_spec_example_50_pages_every_6_hours(api, fixture_server):
    owner = register()
    org_id = create_org(owner)
    put_on_plan(org_id, "growth")  # 50 pages, 3,000 checks, 6h minimum
    start = utcnow() - timedelta(days=1)
    set_period(org_id, start, start + timedelta(days=30))  # a 30-day cycle
    body = owner.post(f"/v1/orgs/{org_id}/usage/preview",
                      json={"add": [{"interval_seconds": 6 * H, "count": 50}]}).json()
    assert body["proposed"]["current_cycle_checks"] == 6000  # "about 6,000 checks in 30 days"
    assert body["allowance"] == 3000 and not body["fits"]
    shortfall = body["proposed"]["projected_checks"] - 3000
    assert body["shortfall"] == shortfall and shortfall >= 3000
    opts = body["options"]
    assert opts["reduce_checks_by"] == shortfall
    assert opts["addon_code"] == "checks_1000"
    assert opts["addon_packs_needed"] == math.ceil(shortfall / 1000)
    assert opts["addon_price_minor"] == opts["addon_packs_needed"] * 500
    longest = max(30, round(body["next_cycle"]["days"]))
    assert opts["max_new_watches_at_interval"] == 3000 // (4 * longest)
    # Smallest whole-hour interval at which 50 pages fit 3,000 in both cycles
    # (12h in 30 days; 13h when the next cycle has 31 days).
    fit_h = next(h for h in range(6, 25) if 50 * math.ceil(longest * 24 / h) <= 3000)
    assert opts["min_interval_to_fit"] == fit_h * H
    assert body["pages"] == {"limit": 50, "current": 0, "requested": 50, "fits": True}

    # Never silently accepted: the 50th page at 6h is refused with the shortfall...
    seed_watches(org_id, 49, 6 * H)
    comp = new_competitor(owner, org_id)
    url = f"{fixture_server.base_url}/acme/pricing"
    r = owner.post(f"/v1/orgs/{org_id}/watches", json={"competitor_id": comp, "url": url,
                                                       "interval_seconds": 6 * H})
    assert r.status_code == 409 and r.json()["code"] == "projected_checks_exceed_allowance"
    d = r.json()["details"]
    assert d["metric"] == "checks_per_cycle" and d["limit"] == 3000
    assert d["requested"] == 50 * 4 * longest and d["current"] == 49 * 4 * longest
    assert d["shortfall"] == d["requested"] - 3000 and d["addon"]["packs_needed"] == math.ceil(d["shortfall"] / 1000)
    assert count(Watch, Watch.org_id == uuid.UUID(org_id)) == 49

    # ...and accepted once a checks add-on covers it.
    with session_scope() as db:
        plans.grant_addon(db, uuid.UUID(org_id), "checks_1000", d["addon"]["packs_needed"], utcnow())
    r = owner.post(f"/v1/orgs/{org_id}/watches", json={"competitor_id": comp, "url": url,
                                                       "interval_seconds": 6 * H})
    assert r.status_code == 201, r.text


def test_interval_change_and_preview_of_changes(api):
    owner = register()
    org_id = create_org(owner, checks_per_cycle=100)
    put_on_plan(org_id, "growth")
    set_limit(org_id, "checks_per_cycle", 100)
    ids = seed_watches(org_id, 2)  # 2 daily: ~62 per cycle
    r = owner.patch(f"/v1/orgs/{org_id}/watches/{ids[0]}", json={"interval_seconds": 6 * H})
    assert r.status_code == 409 and r.json()["code"] == "projected_checks_exceed_allowance"
    body = owner.post(f"/v1/orgs/{org_id}/usage/preview", json={"changes": [
        {"watch_id": ids[0], "interval_seconds": 6 * H}, {"watch_id": ids[1], "status": "paused"}]}).json()
    assert body["fits"] is (body["shortfall"] == 0) and body["pages"]["requested"] == 1
    assert body["proposed"]["projected_checks"] == 4 * round(max(body["cycle"]["days"], body["next_cycle"]["days"]))
    body = owner.post(f"/v1/orgs/{org_id}/usage/preview",
                      json={"changes": [{"watch_id": ids[0], "interval_seconds": H}]}).json()
    assert body["interval_violations"] == [{"watch_id": ids[0], "add_index": None, "requested": H,
                                            "minimum": 6 * H}]
    assert body["fits"] is False
    other = register()
    other_org = create_org(other)
    assert other.post(f"/v1/orgs/{other_org}/usage/preview",
                      json={"changes": [{"watch_id": ids[0], "status": "paused"}]}).status_code == 404


def test_page_slots_add_pages_not_checks(api):
    owner = register()
    org_id = create_org(owner)
    with session_scope() as db:
        plans.grant_addon(db, uuid.UUID(org_id), "page_slots_25", 1, utcnow())
        plans.grant_addon(db, uuid.UUID(org_id), "extra_seat", 2, utcnow())
    sub = owner.get(f"/v1/orgs/{org_id}/subscription").json()
    assert sub["effective_limits"]["active_pages"] == 40
    assert sub["effective_limits"]["checks_per_cycle"] == 450
    assert sub["effective_limits"]["seats"] == 3
    assert sorted((a["code"], a["quantity"], a["total_units"]) for a in sub["addons"]) == [
        ("extra_seat", 2, 2), ("page_slots_25", 1, 25)]
    assert sub["billing"]["provider"] is None and sub["billing"]["checkout_available"] is False
    assert sub["billing"]["state"] == "ok"


# ------------------------------------------------------------ usage


def test_usage_meters_and_exhaustion_date(api):
    owner = register()
    org_id = create_org(owner)
    viewer = add_member_after_seats(owner, org_id)
    seed_watches(org_id, 15)  # all due now, daily
    set_limit(org_id, "checks_per_cycle", 20)
    with session_scope() as db:
        oid = uuid.UUID(org_id)
        for i in range(3):
            res = quota.reserve(db, oid, f"usage:{i}")
            if i < 2:
                quota.commit(db, res, None)
    u = viewer.get(f"/v1/orgs/{org_id}/usage").json()
    assert u["checks"]["committed"] == 2 and u["checks"]["reserved"] == 1 and u["checks"]["used"] == 3
    assert u["checks"]["remaining"] == 17 and u["checks"]["percent_used"] == 15.0
    assert u["active_pages"] == {"limit": 15, "used": 15, "remaining": 0}
    assert u["seats"]["members"] == 2 and u["seats"]["limit"] == 2
    assert u["competitors"]["used"] == 1
    # 17 left: 15 checks now, the 17th tomorrow.
    exhausted = datetime.fromisoformat(u["checks"]["projected_exhaustion_at"])
    assert timedelta(hours=23) < exhausted - utcnow() <= timedelta(days=1)
    assert u["quota_exhausted"] is False and u["browser_seconds"]["limit"] == 1080


def add_member_after_seats(owner, org_id):
    set_limit(org_id, "seats", 2)
    return add_member(owner, org_id, "viewer")


# ------------------------------------------------- reservations & alerts


def _reserve_threads(org_id: uuid.UUID, n: int, prefix: str) -> int:
    barrier = threading.Barrier(n)
    got: list[bool] = []

    def attempt(i: int) -> None:
        barrier.wait()
        with core_db.session_scope() as db:
            got.append(quota.reserve(db, org_id, f"{prefix}:{i}") is not None)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sum(got)


def test_reservation_race_never_overshoots_and_alerts_fire_once(api):
    owner = register()
    org_id = create_org(owner, checks_per_cycle=10)
    oid = uuid.UUID(org_id)
    assert _reserve_threads(oid, 25, "race") == 10
    assert count(QuotaReservation, QuotaReservation.org_id == oid) == 10
    with session_scope() as db:
        rows = db.execute(select(UsageAlert.threshold_pct, UsageAlert.used).where(UsageAlert.org_id == oid)
                          .order_by(UsageAlert.threshold_pct)).all()
    assert [(t, u) for t, u in rows] == [(70, 7), (90, 9), (100, 10)]
    assert sorted(p["threshold_pct"] for p in _alerts(oid)) == [70, 90, 100]
    assert owner.get(f"/v1/orgs/{org_id}/usage").json()["checks"]["alerts_sent"] == [70, 90, 100]

    # Release one and use it again: crosses 100% again, but alerts once per cycle.
    with session_scope() as db:
        res = db.execute(select(QuotaReservation).where(QuotaReservation.org_id == oid).limit(1)).scalar_one()
        quota.release(db, res)
    assert _reserve_threads(oid, 3, "again") == 1
    assert len(_alerts(oid)) == 3

    # A new cycle alerts again.
    start = utcnow() - timedelta(days=2)  # a different cycle key from the trial's
    set_period(org_id, start, start + timedelta(days=30))
    assert _reserve_threads(oid, 7, "next") == 7
    new_key = start.strftime("%Y-%m-%d")
    assert [(p["threshold_pct"], p["used"]) for p in _alerts(oid) if p["period"] == new_key] == [(70, 7)]
    assert len(_alerts(oid)) == 4


def _alerts(oid: uuid.UUID) -> list[dict]:
    with session_scope() as db:
        rows = db.execute(select(Outbox).where(Outbox.topic == "usage.alert")).scalars().all()
        return [r.payload for r in rows if r.payload["org_id"] == str(oid)]


def test_same_logical_check_reserves_once(api):
    owner = register()
    org_id = create_org(owner, checks_per_cycle=5)
    oid = uuid.UUID(org_id)
    barrier = threading.Barrier(8)
    ids: list[uuid.UUID] = []

    def attempt() -> None:
        barrier.wait()
        with core_db.session_scope() as db:
            ids.append(quota.reserve(db, oid, "same-logical-check").id)

    threads = [threading.Thread(target=attempt) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(ids)) == 1 and count(QuotaReservation, QuotaReservation.org_id == oid) == 1
    with session_scope() as db:
        res = db.get(QuotaReservation, ids[0])
        assert quota.commit(db, res, None) is True
        assert quota.commit(db, res, None) is False  # idempotent: one ledger row
    assert count(UsageLedger, UsageLedger.org_id == oid) == 1


def test_304_consumes_one_unit_and_failures_release(session, fixture_server, fetcher, robots, evidence):
    from .helpers import make_org, make_watch

    org = make_org(session, checks=100)
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    make_watch(session, org, src)
    session.commit()

    def run(at: datetime):
        plan = plan_due(session, at)
        assert len(plan.items) == 1
        return execute(session, plan.items[0], fetcher, robots, evidence)

    first = run(utcnow())
    assert first.successful
    session.execute(update(Watch).values(next_due_at=utcnow() - timedelta(minutes=1)))
    session.commit()
    second = run(utcnow() + timedelta(days=1, minutes=1))
    assert second.successful
    assert session.get(FetchRun, second.run_id).status == "not_modified"
    assert count(QuotaReservation, QuotaReservation.status == "committed") == 2
    assert count(UsageLedger) == 2  # a valid 304 is a completed check

    flaky = register_source(session, f"{fixture_server.base_url}/flaky/pricing", robots)
    session.execute(update(Watch).values(status="paused"))
    make_watch(session, org, flaky)
    session.commit()
    control(fixture_server, flaky=50)  # every attempt fails
    third = run(utcnow() + timedelta(days=2, minutes=2))
    assert not third.successful
    assert count(QuotaReservation, QuotaReservation.status == "released") == 1
    assert count(UsageLedger) == 2


def test_stuck_reservations_are_reconciled(api, settings, monkeypatch):
    owner = register()
    org_id = create_org(owner, checks_per_cycle=5)
    oid = uuid.UUID(org_id)
    with session_scope() as db:
        old = quota.reserve(db, oid, "stuck")
        fresh = quota.reserve(db, oid, "fresh")
        old.created_at = utcnow() - timedelta(minutes=settings.stuck_reservation_minutes + 5)
        old_id, fresh_id = old.id, fresh.id
    assert reconcile_reservations() == 1
    with session_scope() as db:
        assert db.get(QuotaReservation, old_id).status == "released"
        assert db.get(QuotaReservation, fresh_id).status == "reserved"
    assert count(UsageLedger) == 0


# --------------------------------------------------------- guardrails


def test_browser_and_source_cost_guardrails(api):
    owner = register()
    org_id = create_org(owner)
    oid = uuid.UUID(org_id)
    seed_watches(org_id, 1)
    now = utcnow()
    with session_scope() as db:
        src = db.execute(select(PublicSource).join(Watch, Watch.source_id == PublicSource.id)
                         .where(Watch.org_id == oid)).scalar_one()
        assert guardrails.check_browser_render(db, oid, src, 60, now).allowed
        assert guardrails.check_browser_render(db, oid, src, 1081, now).reason == "browser_seconds_exhausted"
        run = FetchRun(source_id=src.id, slot_key="render", status="succeeded", browser_ms=1_000_000,
                       estimated_cost_usd=Decimal("0.10"))
        db.add(run)
        db.flush()
        res = quota.reserve(db, oid, "render-check")
        quota.commit(db, res, run.id)
        assert guardrails.browser_seconds_used(db, oid, plans.current_cycle(db, oid, now)) == 1000
        assert guardrails.check_browser_render(db, oid, src, 80, now).allowed  # 1,080 exactly
        assert guardrails.check_browser_render(db, oid, src, 81, now).reason == "browser_seconds_exhausted"
        db.execute(update(Entitlement).where(Entitlement.org_id == oid, Entitlement.metric == plans.BROWSER_SECONDS)
                   .values(limit_value=10_000))
        assert guardrails.check_browser_render(db, oid, src, 60, now).allowed
        src.cost_cap_minor_per_day = 10  # 10 cents a day; 10 spent already
        assert guardrails.check_browser_render(db, oid, src, 60, now).reason == "source_cost_cap_reached"
        db.execute(update(Entitlement).where(Entitlement.org_id == oid, Entitlement.metric == plans.BROWSER_SECONDS)
                   .values(limit_value=0))
        assert guardrails.check_browser_render(db, oid, src, 1, now).reason == "no_browser_allowance"


# ----------------------------------------------------------- downgrade


def _growth_org_for_downgrade():
    owner = register()
    org_id = create_org(owner)
    put_on_plan(org_id, "growth")
    admin = add_member(owner, org_id, "admin")
    analyst = add_member(owner, org_id, "analyst")
    viewer = add_member(owner, org_id, "viewer")
    invite = owner.post(f"/v1/orgs/{org_id}/invites", json={"email": f"late-{org_id[:6]}@example.com",
                                                            "role": "viewer"})
    assert invite.status_code == 201
    watches = seed_watches(org_id, 1, 6 * H) + seed_watches(org_id, 19)  # oldest at 6h, then 19 daily
    end = utcnow() + timedelta(days=20)
    if end.day > 28:  # keep the boundary off clamped month ends
        end += timedelta(days=5)
    set_period(org_id, end - timedelta(days=30), end)
    return owner, org_id, dict(admin=admin, analyst=analyst, viewer=viewer), watches, invite.json()["id"]


def _end_cycle_now(org_id: str) -> datetime:
    """Move the cycle end (and the scheduled change) to just now."""
    boundary = utcnow() - timedelta(minutes=1)
    with session_scope() as db:
        oid = uuid.UUID(org_id)
        db.execute(update(Subscription).where(Subscription.org_id == oid).values(current_period_end=boundary))
        db.execute(update(PlanChange).where(PlanChange.org_id == oid, PlanChange.status == "scheduled")
                   .values(effective_at=boundary))
    return boundary


def _roll_over(org_id: str) -> datetime:
    boundary = _end_cycle_now(org_id)
    with session_scope() as db:
        assert lifecycle.roll_over_due(db, utcnow()) >= 1
    return boundary


def test_downgrade_default_rule_preview_matches_result(api):
    owner, org_id, members, watches, invite_id = _growth_org_for_downgrade()
    users_before = count(User)
    r = members["admin"].post(f"/v1/orgs/{org_id}/subscription/plan-change", json={"plan_code": "starter"})
    assert r.status_code == 403  # Owner only
    preview = owner.post(f"/v1/orgs/{org_id}/subscription/plan-change/preview", json={"plan_code": "starter"})
    assert preview.status_code == 200, preview.text
    assert preview.json()["kind"] == "downgrade" and preview.json()["rule"] == lifecycle.DOWNGRADE_RULE

    r = owner.post(f"/v1/orgs/{org_id}/subscription/plan-change", json={"plan_code": "starter"},
                   headers={"idempotency-key": "downgrade-1"})
    assert r.status_code == 201, r.text
    again = owner.post(f"/v1/orgs/{org_id}/subscription/plan-change", json={"plan_code": "starter"},
                       headers={"idempotency-key": "downgrade-1"})
    assert again.status_code == 201 and again.headers["idempotent-replayed"] == "true"
    assert count(PlanChange, PlanChange.org_id == uuid.UUID(org_id)) == 1
    change = r.json()
    assert change["status"] == "scheduled" and change["to_plan"]["code"] == "starter"
    # Nothing changes before the cycle ends.
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "growth"
    assert members["viewer"].get(f"/v1/orgs/{org_id}/watches").status_code == 200

    boundary = _end_cycle_now(org_id)
    expected = owner.get(f"/v1/orgs/{org_id}/subscription").json()["pending_change"]["outcome"]
    with session_scope() as db:
        assert lifecycle.roll_over_due(db, utcnow()) == 1
    pending = owner.get(f"/v1/orgs/{org_id}/subscription").json()
    assert pending["plan"]["code"] == "starter" and pending["pending_change"] is None
    with session_scope() as db:
        result = db.get(PlanChange, uuid.UUID(change["id"])).result
    for key in ("keep_watch_ids", "pause_watch_ids", "keep_member_ids", "suspend_member_ids", "revoke_invite_ids"):
        assert sorted(result[key]) == sorted(str(x) for x in expected[key]), key

    # The disclosed rule: owner only (1 seat); oldest 15 pages, minus the newest
    # until daily checks fit 450 in both cycles (31 days needs 465); 6h slowed.
    longest = max((plans.add_months(boundary, i + 1) - plans.add_months(boundary, i)).days for i in (0, 1))
    k = 15 if 15 * longest <= 450 else 14
    assert result["keep_member_ids"] == [owner.id]
    assert sorted(result["suspend_member_ids"]) == sorted(m.id for m in members.values())
    assert result["revoke_invite_ids"] == [invite_id]
    assert result["keep_watch_ids"] == watches[:k]
    assert result["pause_watch_ids"] == watches[k:]
    assert result["slow_watches"] == [{"watch_id": watches[0], "from_seconds": 6 * H, "to_seconds": D}]
    assert result["projected_checks"] <= 450
    with session_scope() as db:
        statuses = dict(db.execute(select(Watch.id, Watch.status).where(Watch.org_id == uuid.UUID(org_id))).all())
        assert db.get(Watch, uuid.UUID(watches[0])).interval_seconds == D
        reasons = {w.status_reason for w in db.execute(select(Watch).where(
            Watch.id.in_([uuid.UUID(w) for w in watches[k:]]))).scalars()}
    assert [statuses[uuid.UUID(w)] for w in watches] == ["active"] * k + ["paused"] * (20 - k)
    assert reasons == {f"downgrade:{change['id']}"}

    # Nobody is deleted; suspended members can read during the grace period.
    assert count(User) == users_before
    assert count(Membership, Membership.org_id == uuid.UUID(org_id), Membership.status == "suspended") == 3
    assert count(Invitation, Invitation.id == uuid.UUID(invite_id), Invitation.status == "revoked") == 1
    admin = members["admin"]
    assert admin.get(f"/v1/orgs/{org_id}/watches").status_code == 200
    assert admin.get(f"/v1/orgs/{org_id}/usage").status_code == 200
    r = admin.post(f"/v1/orgs/{org_id}/competitors", json={"name": "nope"})
    assert r.status_code == 403 and r.json()["code"] == "membership_suspended"
    assert pending["grace_until"] is not None
    me = admin.get("/v1/auth/me").json()
    assert [m["status"] for m in me["memberships"] if m["org_id"] == org_id] == ["suspended"]

    # Reactivating needs a free seat.
    r = owner.patch(f"/v1/orgs/{org_id}/members/{admin.id}", json={"status": "active"})
    assert r.status_code == 409 and r.json()["code"] == "seats_limit_reached"
    with session_scope() as db:
        plans.grant_addon(db, uuid.UUID(org_id), "extra_seat", 1, utcnow())
    r = owner.patch(f"/v1/orgs/{org_id}/members/{admin.id}", json={"status": "active"})
    assert r.status_code == 200 and r.json()["status"] == "active"
    assert admin.post(f"/v1/orgs/{org_id}/competitors", json={"name": "back"}).status_code == 201

    # After the grace period, suspended members lose read access too.
    with session_scope() as db:
        db.execute(update(Subscription).where(Subscription.org_id == uuid.UUID(org_id))
                   .values(grace_until=utcnow() - timedelta(minutes=1)))
    r = members["viewer"].get(f"/v1/orgs/{org_id}/watches")
    assert r.status_code == 403 and r.json()["code"] == "membership_suspended"
    assert [p["plan"] for p in _outbox_for(org_id, "subscription.plan_changed")] == ["starter"]


def _outbox_for(org_id: str, topic: str) -> list[dict]:
    with session_scope() as db:
        rows = db.execute(select(Outbox).where(Outbox.topic == topic)).scalars().all()
        return [r.payload for r in rows if r.payload.get("org_id") == org_id]


def test_downgrade_with_user_selection(api):
    owner, org_id, members, watches, invite_id = _growth_org_for_downgrade()
    path = f"/v1/orgs/{org_id}/subscription/plan-change"
    r = owner.post(path, json={"plan_code": "starter", "keep_watch_ids": watches[:16]})
    assert r.status_code == 409 and r.json()["code"] == "selection_exceeds_limit"
    assert r.json()["details"] == {"metric": "active_pages", "limit": 15, "current": 20, "requested": 16}
    r = owner.post(path, json={"plan_code": "starter", "keep_watch_ids": watches[:15]})
    assert r.status_code == 409 and r.json()["details"]["metric"] == "checks_per_cycle"
    assert r.json()["details"]["shortfall"] == r.json()["details"]["requested"] - 450
    r = owner.post(path, json={"plan_code": "starter", "keep_member_ids": [members["admin"].id]})
    assert r.status_code == 409 and r.json()["details"]["metric"] == "seats"
    r = owner.post(path, json={"plan_code": "starter", "keep_watch_ids": [str(uuid.uuid4())]})
    assert r.status_code == 422 and r.json()["code"] == "invalid_selection"

    keep = watches[-10:]  # the newest ten, against the default rule
    r = owner.post(path, json={"plan_code": "starter", "keep_watch_ids": keep, "keep_member_ids": []})
    assert r.status_code == 201, r.text
    assert r.json()["rule"] is None and sorted(r.json()["outcome"]["keep_watch_ids"]) == sorted(keep)
    _roll_over(org_id)
    with session_scope() as db:
        active = {str(w) for w in db.execute(select(Watch.id).where(Watch.org_id == uuid.UUID(org_id),
                                                                    Watch.status == "active")).scalars()}
    assert active == set(keep)


def test_cancel_upgrade_and_rescheduling(api):
    owner = register()
    org_id = create_org(owner)
    path = f"/v1/orgs/{org_id}/subscription/plan-change"
    r = owner.post(path, json={"plan_code": "agency"})
    assert r.status_code == 503 and r.json()["code"] == "billing_not_configured"

    class FakeGateway:
        name = "fake"
        live = tax_added = False

        def start_checkout(self, session, org, user, plan, addons, customer_id):
            return f"https://pay.example/{plan.code}"

    app.dependency_overrides[get_billing] = lambda: FakeGateway()
    r = owner.post(path, json={"plan_code": "agency"})
    assert r.status_code == 202
    assert r.json() == {"status": "redirect", "checkout_url": "https://pay.example/agency"}
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["plan"]["code"] == "starter"
    app.dependency_overrides.pop(get_billing)

    put_on_plan(org_id, "business")
    assert owner.post(path, json={"plan_code": "growth"}).status_code == 201
    second = owner.post(path, json={"plan_code": "starter"})
    assert second.status_code == 201  # replaces the earlier scheduled change
    assert count(PlanChange, PlanChange.org_id == uuid.UUID(org_id), PlanChange.status == "scheduled") == 1
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["pending_change"]["to_plan"]["code"] == "starter"
    assert owner.post(path, json={"plan_code": "business"}).json()["code"] == "already_on_plan"
    assert owner.post(path, json={"plan_code": "nope"}).status_code == 404
    r = owner.delete(path)
    assert r.status_code == 200 and r.json()["status"] == "canceled"
    assert owner.delete(path).status_code == 404
    assert owner.get(f"/v1/orgs/{org_id}/subscription").json()["pending_change"] is None


def test_roll_over_advances_cycles_without_changes(api):
    owner = register()
    org_id = create_org(owner)
    start = utcnow() - timedelta(days=65)
    set_period(org_id, start, plans.add_months(start))
    with session_scope() as db:  # paid: a trial would end instead (test_trial_and_briefs)
        db.execute(update(Subscription).where(Subscription.org_id == uuid.UUID(org_id)).values(status="active"))
    expected, cycles = start, 0
    while plans.add_months(expected) <= utcnow():
        expected, cycles = plans.add_months(expected), cycles + 1
    with session_scope() as db:
        assert lifecycle.roll_over_due(db, utcnow()) == cycles >= 2
    with session_scope() as db:
        sub = db.execute(select(Subscription).where(Subscription.org_id == uuid.UUID(org_id))).scalar_one()
        assert sub.current_period_start <= utcnow() < sub.current_period_end
        assert sub.current_period_start == expected
    with session_scope() as db:
        assert lifecycle.roll_over_due(db, utcnow()) == 0  # idempotent
