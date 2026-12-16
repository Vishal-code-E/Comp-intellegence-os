"""Role matrix (each role against each tenant endpoint) and tenant isolation."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from sqlalchemy import func, select

from comi_core.db import session_scope
from comi_core.models import AuditLog, Competitor

from .api_helpers import ApiUser, Team, add_member, make_team, new_client, seed_event

ALL = {"owner", "admin", "analyst", "viewer"}
TEAM = {"owner", "admin"}
COMPETITORS = {"owner", "admin"}
WATCHES = {"owner", "admin", "analyst"}


class Ctx:
    def __init__(self, team: Team, fixture_server) -> None:
        self.team = team
        self.fixture_server = fixture_server

    def p(self, suffix: str = "") -> str:
        return f"/v1/orgs/{self.team.org_id}{suffix}"

    def url(self) -> str:
        return f"{self.fixture_server.base_url}/acme/pricing?variant={uuid.uuid4().hex[:8]}"

    def _ok(self, r, code: int) -> dict:
        assert r.status_code == code, r.text
        return r.json()

    def competitor(self) -> str:
        r = self.team.owner.post(self.p("/competitors"), json={"name": f"C {uuid.uuid4().hex[:6]}"})
        return self._ok(r, 201)["id"]

    def watch(self) -> str:
        r = self.team.owner.post(self.p("/watches"), json={"competitor_id": self.competitor(), "url": self.url()})
        return self._ok(r, 201)["id"]

    def invite(self) -> str:
        r = self.team.owner.post(self.p("/invites"), json={"email": f"{uuid.uuid4().hex[:8]}@example.com",
                                                          "role": "viewer"})
        return self._ok(r, 201)["id"]

    def member(self) -> str:
        return add_member(self.team.owner, self.team.org_id, "viewer").id

    def event(self) -> str:
        return seed_event(self.team.org_id, self.watch())[0]


Call = Callable[[Ctx, ApiUser], object]

CASES: list[tuple[str, set[str], Call]] = [
    ("get org", ALL, lambda c, u: u.get(c.p())),
    ("list members", ALL, lambda c, u: u.get(c.p("/members"))),
    ("remove member", TEAM, lambda c, u: u.delete(c.p(f"/members/{c.member()}"))),
    ("list invites", TEAM, lambda c, u: u.get(c.p("/invites"))),
    ("create invite", TEAM, lambda c, u: u.post(c.p("/invites"), json={
        "email": f"{uuid.uuid4().hex[:8]}@example.com", "role": "analyst"})),
    ("revoke invite", TEAM, lambda c, u: u.delete(c.p(f"/invites/{c.invite()}"))),
    ("list competitors", ALL, lambda c, u: u.get(c.p("/competitors"))),
    ("create competitor", COMPETITORS, lambda c, u: u.post(c.p("/competitors"), json={"name": "New"})),
    ("read competitor", ALL, lambda c, u: u.get(c.p(f"/competitors/{c.competitor()}"))),
    ("update competitor", COMPETITORS, lambda c, u: u.patch(c.p(f"/competitors/{c.competitor()}"),
                                                            json={"name": "Renamed"})),
    ("archive competitor", COMPETITORS, lambda c, u: u.delete(c.p(f"/competitors/{c.competitor()}"))),
    ("list watches", ALL, lambda c, u: u.get(c.p("/watches"))),
    ("create watch", WATCHES, lambda c, u: u.post(c.p("/watches"), json={
        "competitor_id": c.competitor(), "url": c.url()})),
    ("read watch", ALL, lambda c, u: u.get(c.p(f"/watches/{c.watch()}"))),
    ("update watch", WATCHES, lambda c, u: u.patch(c.p(f"/watches/{c.watch()}"), json={"status": "paused"})),
    ("archive watch", WATCHES, lambda c, u: u.delete(c.p(f"/watches/{c.watch()}"))),
    ("manual check", WATCHES, lambda c, u: u.post(c.p(f"/watches/{c.watch()}/checks"))),
    ("list events", ALL, lambda c, u: u.get(c.p("/events"))),
    ("read event", ALL, lambda c, u: u.get(c.p(f"/events/{c.event()}"))),
]


@pytest.mark.parametrize("name,allowed,call", CASES, ids=[c[0] for c in CASES])
def test_role_matrix(name, allowed, call, dispatched, fixture_server):
    ctx = Ctx(make_team(), fixture_server)
    for role, user in ctx.team.by_role().items():
        r = call(ctx, user)
        if role in allowed:
            assert r.status_code < 300, f"{name}: {role} expected success, got {r.status_code} {r.text}"
        else:
            assert r.status_code == 403, f"{name}: {role} expected 403, got {r.status_code} {r.text}"
            assert r.json()["code"] == "forbidden"
    # A member of another organization learns nothing: 404, never 403.
    r = call(ctx, ctx.team.outsider)
    assert r.status_code == 404, f"{name}: outsider got {r.status_code} {r.text}"
    assert r.json()["code"] == "not_found"
    # No session at all: 401.
    anon = ApiUser(new_client(), "", "", "")
    r = call(ctx, anon)
    assert r.status_code == 401, f"{name}: anonymous got {r.status_code}"


def test_cross_tenant_resource_ids_return_404(api, dispatched, fixture_server):
    """Tenant B, inside its own org path, cannot reach tenant A's resources."""
    team = make_team()
    ctx_a = Ctx(team, fixture_server)
    comp_a, watch_a, invite_a = ctx_a.competitor(), ctx_a.watch(), ctx_a.invite()
    event_a = seed_event(team.org_id, watch_a)[0]
    b, org_b = team.outsider, team.outsider_org
    base = f"/v1/orgs/{org_b}"
    probes = [
        b.get(f"{base}/competitors/{comp_a}"),
        b.patch(f"{base}/competitors/{comp_a}", json={"name": "pwned"}),
        b.delete(f"{base}/competitors/{comp_a}"),
        b.get(f"{base}/watches/{watch_a}"),
        b.patch(f"{base}/watches/{watch_a}", json={"status": "paused"}),
        b.delete(f"{base}/watches/{watch_a}"),
        b.post(f"{base}/watches/{watch_a}/checks"),
        b.get(f"{base}/events/{event_a}"),
        b.delete(f"{base}/invites/{invite_a}"),
        b.delete(f"{base}/members/{team.viewer.id}"),
        b.post(f"{base}/watches", json={"competitor_id": comp_a, "url": ctx_a.url()}),
    ]
    assert [r.status_code for r in probes] == [404] * len(probes), [r.text for r in probes]
    assert b.get(f"{base}/events").json()["items"] == []
    assert b.get(f"{base}/watches").json() == []
    # Nothing in tenant A changed.
    assert team.owner.get(f"/v1/orgs/{team.org_id}/competitors/{comp_a}").json()["status"] == "active"
    assert team.owner.get(f"/v1/orgs/{team.org_id}/watches/{watch_a}").json()["status"] != "paused"
    assert dispatched == []


def test_org_id_in_body_is_ignored(api):
    team = make_team()
    r = team.outsider.post(f"/v1/orgs/{team.outsider_org}/competitors",
                           json={"name": "Sneaky", "org_id": team.org_id})
    assert r.status_code == 201
    with session_scope() as db:
        comp = db.get(Competitor, uuid.UUID(r.json()["id"]))
        assert str(comp.org_id) == team.outsider_org
    assert team.owner.get(f"/v1/orgs/{team.org_id}/competitors").json() == []


def test_removed_member_loses_access(api):
    team = make_team()
    org = f"/v1/orgs/{team.org_id}"
    assert team.owner.delete(f"{org}/members/{team.analyst.id}").status_code == 204
    assert team.analyst.get(org).status_code == 404


def test_every_mutation_writes_an_audit_log(api, dispatched, fixture_server):
    team = make_team()
    ctx = Ctx(team, fixture_server)
    with session_scope() as db:
        before = db.execute(select(func.count()).select_from(AuditLog)).scalar_one()
    wid = ctx.watch()  # competitor.created + source.registered + watch.created
    team.owner.patch(ctx.p(f"/watches/{wid}"), json={"status": "paused"})
    team.owner.delete(ctx.p(f"/watches/{wid}"))
    with session_scope() as db:
        rows = db.execute(select(AuditLog).order_by(AuditLog.created_at)).scalars().all()
        actions = [r.action for r in rows][before:]
        assert actions == ["competitor.created", "source.registered", "watch.created", "watch.updated",
                           "watch.archived"]
        tenant_rows = [r for r in rows[before:] if r.action != "source.registered"]
        assert all(str(r.org_id) == team.org_id and str(r.actor_user_id) == team.owner.id for r in tenant_rows)
        assert all(r.details.get("request_id") for r in tenant_rows)
