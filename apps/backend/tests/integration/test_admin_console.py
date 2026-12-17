"""Operator console access, cost metrics, source pause and watch display states."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select, update

from comi_core.db import session_scope
from comi_core.models import AuditLog, CostAllocation, FetchRun, PublicSource, User, Watch, utcnow
from comi_worker.pipeline import register_source
from comi_worker.scheduler import execute, plan_due

from .api_helpers import create_org, new_client, register
from .helpers import make_org, make_watch

ADMIN = {"x-admin-token": "test-admin-token"}


def make_staff(user) -> None:
    with session_scope() as db:
        db.execute(update(User).where(User.id == uuid.UUID(user.id)).values(is_staff=True))


def test_console_access_rules(api):
    member = register()
    create_org(member)  # an Owner of a tenant is still not staff
    assert member.get("/v1/auth/me").json()["is_staff"] is False
    r = member.get("/v1/admin/console")
    assert r.status_code == 403 and r.json()["code"] == "staff_only"
    assert new_client().get("/v1/admin/console").status_code == 403  # no session, no token
    assert new_client().get("/v1/admin/console", headers={"x-admin-token": "wrong"}).status_code == 403
    assert new_client().get("/v1/admin/console", headers=ADMIN).status_code == 200

    staff = register()
    make_staff(staff)
    assert staff.get("/v1/auth/me").json()["is_staff"] is True
    assert staff.get("/v1/admin/console").status_code == 200
    assert staff.get("/v1/research/sources").status_code == 200  # research routes accept staff too
    # Changes need the CSRF token like every other cookie-authenticated mutation.
    r = staff.client.post(f"/v1/admin/sources/{uuid.uuid4()}/pause", json={"reason": "spike"})
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"
    assert staff.post(f"/v1/admin/sources/{uuid.uuid4()}/pause", json={"reason": "spike"}).status_code == 404


def test_console_costs_shared_savings_and_queue(api, session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    org_a, org_b = make_org(session, "Org A"), make_org(session, "Org B")
    make_watch(session, org_a, src)
    make_watch(session, org_b, src)
    session.commit()
    plan = plan_due(session)
    assert len(plan.items) == 1 and len(plan.items[0].watch_ids) == 2  # one fetch serves both
    execute(session, plan.items[0], fetcher, robots, evidence)

    body = new_client().get("/v1/admin/console", headers=ADMIN).json()
    run = session.execute(select(FetchRun)).scalar_one()
    cost = Decimal(run.estimated_cost_usd)
    assert cost > 0
    row = next(s for s in body["sources"] if s["source_id"] == str(src.id))
    assert row["runs"] == 1 and row["orgs_served"] == 2 and row["active_watches"] == 2
    assert Decimal(row["cost_usd"]) == cost
    assert Decimal(row["shared_savings_usd"]) == cost  # without sharing, two fetches
    assert row["render_ratio"] == 0.0 and row["failed_runs"] == 0
    totals = body["totals"]
    assert totals["runs"] == 1 and Decimal(totals["shared_savings_usd"]) == cost
    allocated = session.execute(select(CostAllocation)).scalars().all()
    assert Decimal(totals["allocated_usd"]) + Decimal(totals["unallocated_usd"]) == sum(a.amount_usd for a in allocated)
    assert {o["org_name"] for o in body["orgs"]} == {"Org A", "Org B"}
    assert all(o["checks_committed"] == 1 and o["runs_served"] == 1 for o in body["orgs"])
    assert body["queue"]["due_now"] == 0 and body["queue"]["reservations_open"] == 0

    session.execute(update(Watch).values(next_due_at=utcnow() - timedelta(hours=1)))
    session.commit()
    queue = new_client().get("/v1/admin/console", headers=ADMIN).json()["queue"]
    assert queue["due_now"] == 2 and queue["overdue"] == 2 and queue["oldest_overdue_seconds"] >= 3600


def test_operator_pause_stops_collection_for_all_tenants(api, dispatched, fixture_server):
    owner = register()
    org_id = create_org(owner)
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "Acme"}).json()["id"]
    watch = owner.post(f"/v1/orgs/{org_id}/watches", json={
        "competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"}).json()
    staff = register()
    make_staff(staff)

    r = staff.post(f"/v1/admin/sources/{watch['source_id']}/pause", json={"reason": "cost spike"})
    assert r.status_code == 200 and r.json()["policy_status"] == "paused"
    shown = owner.get(f"/v1/orgs/{org_id}/watches/{watch['id']}").json()
    assert shown["status"] == "paused" and "operator" in shown["status_reason"]
    r = owner.post(f"/v1/orgs/{org_id}/watches/{watch['id']}/checks")
    assert r.status_code == 409 and dispatched == []
    with session_scope() as db:
        assert plan_due(db, utcnow() + timedelta(days=2)).items == []
        assert db.execute(select(AuditLog.action).where(AuditLog.action == "source.paused")).scalar_one()
    assert staff.post(f"/v1/admin/sources/{watch['source_id']}/pause", json={"reason": "again"}).status_code == 409

    assert staff.post(f"/v1/admin/sources/{watch['source_id']}/resume", json={"reason": "fixed upstream"}).json()["policy_status"] == "approved"
    assert owner.get(f"/v1/orgs/{org_id}/watches/{watch['id']}").json()["status"] == "baseline_pending"
    assert owner.post(f"/v1/orgs/{org_id}/watches/{watch['id']}/checks").status_code == 202


def test_watch_display_states_failed_and_stale(api, fixture_server):
    owner = register()
    org_id = create_org(owner)
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "Acme"}).json()["id"]
    watch = owner.post(f"/v1/orgs/{org_id}/watches", json={
        "competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"}).json()
    path = f"/v1/orgs/{org_id}/watches/{watch['id']}"
    with session_scope() as db:
        db.execute(update(PublicSource).where(PublicSource.id == uuid.UUID(watch["source_id"]))
                   .values(health_status="failing"))
    assert owner.get(path).json()["status"] == "failed"
    with session_scope() as db:
        db.execute(update(PublicSource).where(PublicSource.id == uuid.UUID(watch["source_id"]))
                   .values(health_status="healthy", last_success_at=utcnow() - timedelta(days=3)))
        db.execute(update(Watch).where(Watch.id == uuid.UUID(watch["id"])).values(status="active"))
    assert owner.get(path).json()["status"] == "stale"  # daily watch, no success for 3 days
    assert owner.get(f"/v1/orgs/{org_id}/watches").json()[0]["status"] == "stale"
    with session_scope() as db:
        db.execute(update(PublicSource).where(PublicSource.id == uuid.UUID(watch["source_id"]))
                   .values(last_success_at=utcnow()))
    assert owner.get(path).json()["status"] == "active"
