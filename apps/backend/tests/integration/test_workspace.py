"""Signalmark web app endpoints: feed summary, saved changes, audit log,
workspace rename, profile and the public contact form."""

from __future__ import annotations

from datetime import timedelta

from comi_core.models import utcnow

from .api_helpers import make_team, new_client, outbox, seed_event


def _watch(team, fixture_server, org=None, owner=None, name="Acme", path="/acme/pricing"):
    org = org or team.org_id
    owner = owner or team.owner
    comp = owner.post(f"/v1/orgs/{org}/competitors", json={"name": name}).json()["id"]
    r = owner.post(f"/v1/orgs/{org}/watches", json={"competitor_id": comp, "url": f"{fixture_server.base_url}{path}"})
    assert r.status_code == 201, r.text
    return comp, r.json()["id"]


# ----------------------------------------------------------------- summary


def test_summary_counts_by_type_competitor_and_day(api, fixture_server):
    team = make_team()
    org = team.org_id
    comp, wid = _watch(team, fixture_server)
    now = utcnow()
    seed_event(org, wid, event_type="price_increase", confirmed_at=now - timedelta(minutes=5))
    seed_event(org, wid, event_type="price_increase", confirmed_at=now - timedelta(days=1))
    seed_event(org, wid, event_type="plan_added", confirmed_at=now - timedelta(days=2))
    seed_event(org, wid, event_type="price_decrease", confirmed_at=now - timedelta(days=9))  # previous window
    seed_event(org, wid, event_type="price_decrease", confirmed_at=now - timedelta(days=30))  # outside both

    r = team.viewer.get(f"/v1/orgs/{org}/events/summary?days=7")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["days"] == 7 and s["total"] == 3 and s["previous_total"] == 1
    assert s["by_type"] == [{"event_type": "price_increase", "count": 2}, {"event_type": "plan_added", "count": 1}]
    assert s["by_competitor"] == [{"competitor_id": comp, "competitor_name": "Acme", "count": 3}]
    assert len(s["daily"]) == 7 and sum(d["count"] for d in s["daily"]) == 3
    assert s["daily"][-1]["date"] == now.date().isoformat() and s["daily"][-1]["count"] >= 1


def test_summary_is_tenant_scoped_and_validated(api, fixture_server):
    team = make_team()
    _, wid = _watch(team, fixture_server)
    seed_event(team.org_id, wid)
    other = team.outsider.get(f"/v1/orgs/{team.outsider_org}/events/summary").json()
    assert other["total"] == 0 and other["by_type"] == []
    assert team.outsider.get(f"/v1/orgs/{team.org_id}/events/summary").status_code == 404
    assert team.owner.get(f"/v1/orgs/{team.org_id}/events/summary?days=0").status_code == 422
    assert team.owner.get(f"/v1/orgs/{team.org_id}/events/summary?days=91").status_code == 422
    # The detail route still resolves UUIDs.
    assert team.owner.get(f"/v1/orgs/{team.org_id}/events/not-a-uuid").status_code == 422


# ------------------------------------------------------------------- saved


def test_saved_changes_are_personal_and_idempotent(api, fixture_server):
    team = make_team()
    org = team.org_id
    _, wid = _watch(team, fixture_server)
    first, _ = seed_event(org, wid, confirmed_at=utcnow() - timedelta(hours=2))
    second, _ = seed_event(org, wid, confirmed_at=utcnow() - timedelta(hours=1))

    for eid in (first, second, first):  # saving twice is a no-op
        assert team.viewer.client.put(f"/v1/orgs/{org}/saved/{eid}",
                                      headers={"x-csrf-token": team.viewer.csrf}).status_code == 204
    saved = team.viewer.get(f"/v1/orgs/{org}/saved").json()
    assert [s["id"] for s in saved] == [second, first]
    assert saved[0]["competitor_name"] == "Acme" and saved[0]["saved_at"]
    assert team.viewer.get(f"/v1/orgs/{org}/saved/ids").json() == {"ids": [second, first]}
    # Other members don't see these saves.
    assert team.analyst.get(f"/v1/orgs/{org}/saved").json() == []

    assert team.viewer.delete(f"/v1/orgs/{org}/saved/{first}").status_code == 204
    assert team.viewer.delete(f"/v1/orgs/{org}/saved/{first}").status_code == 204
    assert team.viewer.get(f"/v1/orgs/{org}/saved/ids").json() == {"ids": [second]}


def test_saved_rejects_other_tenants_events_and_missing_csrf(api, fixture_server):
    team = make_team()
    _, wid = _watch(team, fixture_server)
    eid, _ = seed_event(team.org_id, wid)
    out = team.outsider
    assert out.client.put(f"/v1/orgs/{team.outsider_org}/saved/{eid}",
                          headers={"x-csrf-token": out.csrf}).status_code == 404
    assert out.client.put(f"/v1/orgs/{team.org_id}/saved/{eid}",
                          headers={"x-csrf-token": out.csrf}).status_code == 404
    assert team.owner.client.put(f"/v1/orgs/{team.org_id}/saved/{eid}").status_code == 403


# ------------------------------------------------------------------- audit


def test_audit_log_is_admin_only_newest_first_and_filtered(api, fixture_server):
    team = make_team()
    org = team.org_id
    _watch(team, fixture_server)
    r = team.admin.get(f"/v1/orgs/{org}/audit?limit=2")
    assert r.status_code == 200, r.text
    page = r.json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    assert page["items"][0]["created_at"] >= page["items"][1]["created_at"]
    rest = team.admin.get(f"/v1/orgs/{org}/audit?limit=100&cursor={page['next_cursor']}").json()["items"]
    actions = [e["action"] for e in page["items"] + rest]
    assert {"org.created", "invite.created", "competitor.created", "watch.created"} <= set(actions)
    for entry in page["items"] + rest:
        assert "request_id" not in entry["details"]
    invites = team.owner.get(f"/v1/orgs/{org}/audit?action=invite.").json()["items"]
    assert invites and all(e["action"].startswith("invite.") for e in invites)
    created = next(e for e in invites if e["action"] == "invite.created")
    assert created["actor_email"] == team.owner.email and created["details"]["role"] in {"admin", "analyst", "viewer"}

    for user in (team.analyst, team.viewer):
        assert user.get(f"/v1/orgs/{org}/audit").status_code == 403
    assert team.outsider.get(f"/v1/orgs/{org}/audit").status_code == 404
    assert team.owner.get(f"/v1/orgs/{org}/audit?cursor=garbage").status_code == 422
    # Another organization's activity never leaks in.
    assert all(e["details"].get("name") != "Other Org" for e in page["items"] + rest)


# ---------------------------------------------------------------- settings


def test_rename_workspace(api):
    team = make_team()
    org = team.org_id
    r = team.admin.patch(f"/v1/orgs/{org}", json={"name": "  Northpeak Research  "})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Northpeak Research"
    me = team.viewer.get("/v1/auth/me").json()
    assert next(m for m in me["memberships"] if m["org_id"] == org)["org_name"] == "Northpeak Research"
    assert team.analyst.patch(f"/v1/orgs/{org}", json={"name": "Nope"}).status_code == 403
    assert team.owner.patch(f"/v1/orgs/{org}", json={"name": "   "}).status_code == 422
    assert team.owner.patch(f"/v1/orgs/{org}", json={"name": ""}).status_code == 422
    renamed = team.owner.get(f"/v1/orgs/{org}/audit?action=org.renamed").json()["items"]
    assert renamed[0]["details"] == {"name": "Northpeak Research", "previous": "Acme Intelligence"}


def test_update_profile_display_name(api):
    team = make_team()
    r = team.viewer.patch("/v1/auth/me", json={"display_name": "  Nila Dev "})
    assert r.status_code == 200 and r.json()["display_name"] == "Nila Dev"
    members = team.owner.get(f"/v1/orgs/{team.org_id}/members").json()
    assert any(m["display_name"] == "Nila Dev" for m in members)
    assert team.viewer.patch("/v1/auth/me", json={"display_name": ""}).json()["display_name"] is None
    assert team.viewer.client.patch("/v1/auth/me", json={"display_name": "x"}).status_code == 403  # CSRF
    assert new_client().patch("/v1/auth/me", json={"display_name": "x"}).status_code == 401


# ----------------------------------------------------------------- contact


def test_contact_form_stores_message_and_rate_limits(api):
    client = new_client()
    body = {"name": "Alex Morgan", "email": "Alex@Example.com", "topic": "sales",
            "message": "We'd like to follow 40 competitors."}
    r = client.post("/v1/contact", json=body)
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "received"
    stored = outbox("support.contact")
    assert stored[-1]["email"] == "alex@example.com" and stored[-1]["reference"] == r.json()["reference"]
    assert stored[-1]["user_id"] is None

    assert client.post("/v1/contact", json={**body, "email": "not-an-email"}).status_code == 422
    assert client.post("/v1/contact", json={**body, "message": "short"}).status_code == 422
    assert client.post("/v1/contact", json={**body, "topic": "spam"}).status_code == 422
    codes = [client.post("/v1/contact", json=body).status_code for _ in range(6)]
    assert codes[-1] == 429
