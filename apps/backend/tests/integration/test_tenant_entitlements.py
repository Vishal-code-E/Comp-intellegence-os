"""Seats, invitations, entitlement limits, quota reservation and idempotency."""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from comi_api import tenancy
from comi_api.dispatch import get_dispatcher
from comi_api.errors import ApiError
from comi_api.main import app
from comi_core import db as core_db
from comi_core.db import session_scope
from comi_core.models import (
    AuditLog, Competitor, IdempotencyKey, Invitation, Membership, QuotaReservation, utcnow,
)

from .api_helpers import (
    add_member, create_org, invite_token_for, make_team, register, seed_event, set_limit,
)


def count(model, *where) -> int:
    with session_scope() as db:
        return db.execute(select(func.count()).select_from(model).where(*where)).scalar_one()


def org_usage(user, org_id):
    return user.get(f"/v1/orgs/{org_id}").json()["usage"]


# ------------------------------------------------------------- seats


def test_new_org_gets_starter_plan_and_owner_counts_as_seat(api):
    owner = register()
    r = owner.post("/v1/orgs", json={"name": "Solo"})
    assert r.status_code == 201
    body = r.json()
    assert body["role"] == "owner" and body["plan"]["code"] == "starter"
    assert body["limits"] == {"seats": 1, "competitors": 3, "active_pages": 15, "checks_per_cycle": 450,
                              "min_interval_seconds": 86400, "browser_seconds_per_cycle": 1080}
    assert body["usage"]["seats_used"] == 1
    # Starter has one seat and the owner holds it.
    r = owner.post(f"/v1/orgs/{body['id']}/invites", json={"email": "two@example.com", "role": "viewer"})
    assert r.status_code == 409 and r.json()["code"] == "seats_limit_reached"
    assert r.json()["details"] == {"metric": "seats", "limit": 1, "current": 1, "requested": 2}


def test_concurrent_invites_at_seat_cap_only_one_succeeds(api):
    owner = register()
    org_id = uuid.UUID(create_org(owner, seats=2))  # owner + one more
    n = 8
    barrier = threading.Barrier(n)
    results: list[str] = []
    lock = threading.Lock()

    def attempt(i: int) -> None:
        db = core_db.session_factory()()
        try:
            barrier.wait()
            tenancy.create_invite(db, org_id, uuid.UUID(owner.id), f"racer{i}@example.com", "viewer")
            db.commit()
            outcome = "ok"
        except ApiError as exc:
            db.rollback()
            outcome = exc.code
        finally:
            db.close()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok"] + ["seats_limit_reached"] * (n - 1)
    assert count(Invitation, Invitation.org_id == org_id, Invitation.status == "pending") == 1


def test_concurrent_invites_through_the_api(api):
    owner = register()
    org_id = create_org(owner, seats=3)  # owner + two
    n = 6
    barrier = threading.Barrier(n)
    codes: list[int] = []

    def attempt(i: int) -> None:
        barrier.wait()
        r = owner.post(f"/v1/orgs/{org_id}/invites", json={"email": f"api{i}@example.com", "role": "viewer"})
        codes.append(r.status_code)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [201, 201] + [409] * (n - 2)


def test_revoke_and_expiry_release_seats_and_acceptance_consumes(api):
    owner = register()
    org_id = create_org(owner, seats=2)
    base = f"/v1/orgs/{org_id}"
    invitee = register()
    inv = owner.post(f"{base}/invites", json={"email": invitee.email, "role": "analyst"}).json()
    assert org_usage(owner, org_id)["seats_used"] == 2
    assert owner.post(f"{base}/invites", json={"email": "x@example.com", "role": "viewer"}).status_code == 409

    # Revoke releases the seat.
    r = owner.delete(f"{base}/invites/{inv['id']}")
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    assert org_usage(owner, org_id)["seats_used"] == 1
    assert invitee.post("/v1/invites/accept", json={"token": invite_token_for(inv["id"])}).status_code == 410

    # Expiry releases the seat (even before the sweeper runs).
    inv2 = owner.post(f"{base}/invites", json={"email": invitee.email, "role": "analyst"}).json()
    with session_scope() as db:
        db.execute(update(Invitation).where(Invitation.id == uuid.UUID(inv2["id"]))
                   .values(expires_at=utcnow() - timedelta(minutes=1)))
    assert org_usage(owner, org_id)["seats_used"] == 1
    r = invitee.post("/v1/invites/accept", json={"token": invite_token_for(inv2["id"])})
    assert r.status_code == 410 and r.json()["code"] == "invite_expired"
    assert count(Invitation, Invitation.id == uuid.UUID(inv2["id"]), Invitation.status == "expired") == 1

    # Acceptance consumes the reservation: usage stays at 2, invite -> member.
    inv3 = owner.post(f"{base}/invites", json={"email": invitee.email, "role": "analyst"}).json()
    assert org_usage(owner, org_id)["seats_used"] == 2
    r = invitee.post("/v1/invites/accept", json={"token": invite_token_for(inv3["id"])})
    assert r.status_code == 200 and r.json() == {"org_id": org_id, "role": "analyst"}
    usage = org_usage(owner, org_id)
    assert (usage["seats_used"], usage["members"], usage["pending_invites"]) == (2, 2, 0)
    # Token is single use.
    assert invitee.post("/v1/invites/accept", json={"token": invite_token_for(inv3["id"])}).status_code == 409


def test_invite_requires_matching_verified_email(api):
    owner = register()
    org_id = create_org(owner, seats=5)
    target = register(verify=False)
    inv = owner.post(f"/v1/orgs/{org_id}/invites", json={"email": target.email, "role": "viewer"}).json()
    token = invite_token_for(inv["id"])
    r = target.post("/v1/invites/accept", json={"token": token})
    assert r.status_code == 403 and r.json()["code"] == "email_not_verified"
    other = register()
    r = other.post("/v1/invites/accept", json={"token": token})
    assert r.status_code == 403 and r.json()["code"] == "invite_email_mismatch"
    assert other.post("/v1/invites/accept", json={"token": "nope"}).status_code == 404
    # Invite emails are matched case-insensitively.
    inv2 = owner.post(f"/v1/orgs/{org_id}/invites",
                      json={"email": other.email.upper(), "role": "viewer"}).json()
    assert other.post("/v1/invites/accept", json={"token": invite_token_for(inv2["id"])}).status_code == 200


def test_invite_conflicts(api):
    team = make_team()
    base = f"/v1/orgs/{team.org_id}"
    r = team.owner.post(f"{base}/invites", json={"email": team.viewer.email, "role": "viewer"})
    assert r.status_code == 409 and r.json()["code"] == "already_member"
    team.owner.post(f"{base}/invites", json={"email": "dup@example.com", "role": "viewer"})
    r = team.owner.post(f"{base}/invites", json={"email": "dup@example.com", "role": "viewer"})
    assert r.status_code == 409 and r.json()["code"] == "invite_exists"
    r = team.owner.post(f"{base}/invites", json={"email": "own@example.com", "role": "owner"})
    assert r.status_code == 422 and r.json()["code"] == "validation_error"


def test_downgrade_never_removes_members(api):
    team = make_team()  # 4 members
    set_limit(team.org_id, "seats", 1)
    members = team.owner.get(f"/v1/orgs/{team.org_id}/members").json()
    assert len(members) == 4
    assert team.viewer.get(f"/v1/orgs/{team.org_id}").status_code == 200
    r = team.owner.post(f"/v1/orgs/{team.org_id}/invites", json={"email": "n@example.com", "role": "viewer"})
    assert r.status_code == 409 and r.json()["details"]["current"] == 4


def test_member_removal_rules(api):
    team = make_team()
    base = f"/v1/orgs/{team.org_id}/members"
    assert team.admin.delete(f"{base}/{team.owner.id}").status_code == 403
    second_admin = add_member(team.owner, team.org_id, "admin")
    assert team.admin.delete(f"{base}/{second_admin.id}").status_code == 403
    r = team.owner.delete(f"{base}/{team.owner.id}")
    assert r.status_code == 409 and r.json()["code"] == "last_owner"
    assert team.viewer.delete(f"{base}/{team.viewer.id}").status_code == 204  # leave
    assert team.owner.delete(f"{base}/{uuid.uuid4()}").status_code == 404
    with session_scope() as db:
        removed = db.execute(select(Membership).where(Membership.user_id == uuid.UUID(team.viewer.id))).scalar_one()
        assert removed.status == "removed"
        assert db.execute(select(AuditLog).where(AuditLog.action == "member.removed")).scalars().first()


# ------------------------------------------------- competitor and page limits


def test_competitor_limit_and_archive(api, fixture_server):
    owner = register()
    org_id = create_org(owner)  # starter: 3 competitors
    base = f"/v1/orgs/{org_id}/competitors"
    ids = [owner.post(base, json={"name": f"C{i}"}).json()["id"] for i in range(3)]
    r = owner.post(base, json={"name": "C3"})
    assert r.status_code == 409 and r.json()["code"] == "competitors_limit_reached"
    # Archive (DELETE) frees a slot and archives its watches.
    w = owner.post(f"/v1/orgs/{org_id}/watches", json={
        "competitor_id": ids[0], "url": f"{fixture_server.base_url}/acme/pricing"}).json()
    r = owner.delete(f"{base}/{ids[0]}")
    assert r.status_code == 200 and r.json()["status"] == "archived"
    assert owner.get(f"/v1/orgs/{org_id}/watches/{w['id']}").json()["status"] == "archived"
    assert owner.post(base, json={"name": "C3"}).status_code == 201
    # Reactivating the archived competitor checks the limit again.
    r = owner.patch(f"{base}/{ids[0]}", json={"status": "active"})
    assert r.status_code == 409
    assert owner.get(base, params={"status": "all"}).json().__len__() == 4
    with session_scope() as db:  # archived, never deleted
        assert db.get(Competitor, uuid.UUID(ids[0])) is not None


def test_watch_page_limit_interval_and_duplicates(api, fixture_server):
    owner = register()
    org_id = create_org(owner, active_pages=2)  # starter min interval: 24h
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "Acme"}).json()["id"]
    base = f"/v1/orgs/{org_id}/watches"
    url = f"{fixture_server.base_url}/acme/pricing"

    r = owner.post(base, json={"competitor_id": comp, "url": url, "interval_seconds": 6 * 3600})
    assert r.status_code == 409 and r.json()["code"] == "interval_below_plan_minimum"
    w1 = owner.post(base, json={"competitor_id": comp, "url": url})
    assert w1.status_code == 201, w1.text
    assert w1.json()["interval_seconds"] == 86400 and w1.json()["status"] == "baseline_pending"
    r = owner.post(base, json={"competitor_id": comp, "url": url + "?utm_source=x"})  # same canonical URL
    assert r.status_code == 409 and r.json()["code"] == "duplicate_watch"
    assert owner.post(base, json={"competitor_id": comp, "url": url + "?plan=a"}).status_code == 201
    r = owner.post(base, json={"competitor_id": comp, "url": url + "?plan=b"})
    assert r.status_code == 409 and r.json()["code"] == "active_pages_limit_reached"

    # Pausing frees a page slot; resuming re-checks the limit.
    wid = w1.json()["id"]
    assert owner.patch(f"{base}/{wid}", json={"status": "paused"}).json()["status"] == "paused"
    assert owner.post(base, json={"competitor_id": comp, "url": url + "?plan=b"}).status_code == 201
    r = owner.patch(f"{base}/{wid}", json={"status": "active"})
    assert r.status_code == 409 and r.json()["code"] == "active_pages_limit_reached"
    r = owner.patch(f"{base}/{wid}", json={"interval_seconds": 3600})
    assert r.status_code == 409
    # Archive is final; an archived watch frees its source for a new watch.
    assert owner.delete(f"{base}/{wid}").json()["status"] == "archived"
    assert owner.patch(f"{base}/{wid}", json={"status": "active"}).json()["code"] == "watch_archived"


def test_watch_url_validation_never_bypasses_policy(api, fixture_server):
    owner = register()
    org_id = create_org(owner)
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "Acme"}).json()["id"]
    base = f"/v1/orgs/{org_id}/watches"
    r = owner.post(base, json={"competitor_id": comp, "url": "http://10.0.0.1/pricing"})
    assert r.status_code == 422 and r.json()["code"] == "non_public_address"
    r = owner.post(base, json={"competitor_id": comp, "url": "file:///etc/passwd"})
    assert r.status_code == 422
    r = owner.post(base, json={"competitor_id": comp, "url": f"{fixture_server.base_url}/private/pricing"})
    assert r.status_code == 422 and r.json()["code"] == "source_disallowed"
    assert r.json()["details"]["policy_status"] == "disallowed"
    assert owner.get(base).json() == []


# ------------------------------------------------------------ manual checks


def _watch(owner, org_id, fixture_server):
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "Acme"}).json()["id"]
    r = owner.post(f"/v1/orgs/{org_id}/watches", json={
        "competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_manual_check_reserves_quota_and_exhaustion_returns_409(dispatched, fixture_server):
    owner = register()
    org_id = create_org(owner)
    wid = _watch(owner, org_id, fixture_server)
    set_limit(org_id, "checks_per_cycle", 1)  # schedules are checked at creation; cap afterwards
    path = f"/v1/orgs/{org_id}/watches/{wid}/checks"
    r = owner.post(path)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["job_id"] == "job-1" and body["status"] == "queued"
    assert body["logical_check_id"].startswith(f"manual:{wid}:")
    assert len(dispatched) == 1 and [str(w) for w in dispatched[0].watch_ids] == [wid]
    assert count(QuotaReservation, QuotaReservation.status == "reserved") == 1

    r = owner.post(path)
    assert r.status_code == 409 and r.json()["code"] == "quota_exhausted"
    assert r.json()["details"]["limit"] == 1 and r.json()["details"]["used"] == 1
    assert len(dispatched) == 1
    # Exhaustion pauses checks, not reads.
    assert owner.get(f"/v1/orgs/{org_id}/watches/{wid}").status_code == 200
    assert owner.get(f"/v1/orgs/{org_id}/events").status_code == 200
    assert owner.get(f"/v1/orgs/{org_id}").json()["usage"]["checks_used"] == 1


def test_dispatch_failure_releases_reservation(api, fixture_server):
    owner = register()
    org_id = create_org(owner)
    wid = _watch(owner, org_id, fixture_server)
    set_limit(org_id, "checks_per_cycle", 1)
    calls = []

    def flaky(item):
        calls.append(item)
        if len(calls) == 1:
            raise ConnectionError("broker down")
        return "job-ok", "queued"

    app.dependency_overrides[get_dispatcher] = lambda: flaky
    path = f"/v1/orgs/{org_id}/watches/{wid}/checks"
    r = owner.post(path, headers={"idempotency-key": "check-1"})
    assert r.status_code == 503 and r.json()["code"] == "dispatch_failed"
    assert count(QuotaReservation, QuotaReservation.status == "released") == 1
    # 5xx is not stored under the idempotency key, so the client can retry it.
    r = owner.post(path, headers={"idempotency-key": "check-1"})
    assert r.status_code == 202 and r.json()["job_id"] == "job-ok"


def test_manual_check_rate_limit(dispatched, fixture_server, monkeypatch, settings):
    monkeypatch.setattr(settings, "manual_check_rate_per_watch", "2/hour")
    owner = register()
    org_id = create_org(owner)
    wid = _watch(owner, org_id, fixture_server)
    path = f"/v1/orgs/{org_id}/watches/{wid}/checks"
    assert [owner.post(path).status_code for _ in range(2)] == [202, 202]
    r = owner.post(path)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited" and "retry-after" in r.headers
    assert len(dispatched) == 2


def test_paused_watch_cannot_be_checked(dispatched, fixture_server):
    owner = register()
    org_id = create_org(owner)
    wid = _watch(owner, org_id, fixture_server)
    owner.patch(f"/v1/orgs/{org_id}/watches/{wid}", json={"status": "paused"})
    r = owner.post(f"/v1/orgs/{org_id}/watches/{wid}/checks")
    assert r.status_code == 409 and r.json()["code"] == "watch_not_checkable"
    assert dispatched == []


# -------------------------------------------------------------- idempotency


def test_duplicate_idempotency_key_replays_without_side_effects(api):
    team = make_team()
    base = f"/v1/orgs/{team.org_id}/competitors"
    h = {"idempotency-key": "create-acme-1"}
    first = team.owner.post(base, json={"name": "Acme"}, headers=h)
    second = team.owner.post(base, json={"name": "Acme"}, headers=h)
    assert first.status_code == second.status_code == 201
    assert second.json() == first.json()
    assert second.headers.get("idempotent-replayed") == "true"
    assert "idempotent-replayed" not in first.headers
    assert count(Competitor, Competitor.name == "Acme") == 1
    assert count(AuditLog, AuditLog.action == "competitor.created") == 1

    # Same key, different request: rejected, nothing created.
    r = team.owner.post(base, json={"name": "Other"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "idempotency_key_reused"
    # Keys are scoped per user.
    assert team.admin.post(base, json={"name": "Acme"}, headers=h).status_code == 201
    assert count(Competitor, Competitor.name == "Acme") == 2


def test_idempotent_manual_check_reserves_once(dispatched, fixture_server):
    owner = register()
    org_id = create_org(owner)
    wid = _watch(owner, org_id, fixture_server)
    path = f"/v1/orgs/{org_id}/watches/{wid}/checks"
    h = {"idempotency-key": "manual-1"}
    a, b = owner.post(path, headers=h), owner.post(path, headers=h)
    assert a.status_code == b.status_code == 202 and a.json() == b.json()
    assert len(dispatched) == 1
    assert count(QuotaReservation) == 1


def test_idempotency_key_mismatch_and_4xx_replay(api):
    owner = register()
    org_id = create_org(owner)
    base = f"/v1/orgs/{org_id}/competitors"
    with session_scope() as db:
        db.add(IdempotencyKey(user_id=uuid.UUID(owner.id), key="busy", method="POST", path=base,
                              request_hash="x" * 64))
    r = owner.post(base, json={"name": "A"}, headers={"idempotency-key": "busy"})
    assert r.status_code == 422 and r.json()["code"] == "idempotency_key_reused"
    # A 4xx outcome is replayed, not re-executed.
    for i in range(3):
        owner.post(base, json={"name": f"C{i}"})
    h = {"idempotency-key": "over-limit"}
    first = owner.post(base, json={"name": "C4"}, headers=h)
    assert first.status_code == 409
    set_limit(org_id, "competitors", 10)
    second = owner.post(base, json={"name": "C4"}, headers=h)
    assert second.status_code == 409 and second.headers.get("idempotent-replayed") == "true"


def test_idempotency_in_progress_same_request(api):
    owner = register()
    org_id = create_org(owner)
    path = f"/v1/orgs/{org_id}/competitors"
    from starlette.requests import Request

    from comi_api.idempotency import _request_hash

    body = b'{"name":"Busy"}'
    scope = {"type": "http", "method": "POST", "path": path, "query_string": b"", "headers": []}
    req_hash = _request_hash(Request(scope), body)
    with session_scope() as db:
        db.add(IdempotencyKey(user_id=uuid.UUID(owner.id), key="busy2", method="POST", path=path,
                              request_hash=req_hash))
    r = owner.post(path, content=body, headers={"idempotency-key": "busy2", "content-type": "application/json"})
    assert r.status_code == 409 and r.json()["code"] == "idempotency_in_progress"


@pytest.mark.parametrize("key", ["", "x" * 201])
def test_invalid_idempotency_key(api, key):
    owner = register()
    r = owner.post("/v1/orgs", json={"name": "A"}, headers={"idempotency-key": key})
    assert r.status_code == 422 and r.json()["code"] == "invalid_idempotency_key"


# ------------------------------------------------------------------ events


def test_events_cursor_pagination_and_filters(api, fixture_server):
    team = make_team()
    org = team.org_id
    comp = team.owner.post(f"/v1/orgs/{org}/competitors", json={"name": "Acme"}).json()["id"]
    wid = team.owner.post(f"/v1/orgs/{org}/watches", json={
        "competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"}).json()["id"]
    now = utcnow()
    seeded = [seed_event(org, wid, confirmed_at=now - timedelta(hours=i),
                         event_type="price_increase" if i % 2 == 0 else "price_decrease",
                         confidence="0.900" if i < 3 else "0.500")[0] for i in range(5)]
    base = f"/v1/orgs/{org}/events"
    seen, cursor = [], None
    while True:
        page = team.viewer.get(base, params={"limit": 2, **({"cursor": cursor} if cursor else {})}).json()
        seen += [e["id"] for e in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == seeded  # newest first, no gaps or repeats

    def ids(**params):
        return [e["id"] for e in team.viewer.get(base, params=params).json()["items"]]

    assert ids(type="price_decrease") == [seeded[1], seeded[3]]
    assert ids(type=["price_decrease", "price_increase"]) == seeded
    assert ids(min_confidence=0.8) == seeded[:3]
    assert ids(since=(now - timedelta(hours=1, minutes=30)).isoformat()) == seeded[:2]
    assert ids(until=(now - timedelta(hours=3, minutes=30)).isoformat()) == [seeded[4]]
    assert ids(competitor_id=str(uuid.uuid4())) == []
    assert ids(watch_id=wid) == seeded
    r = team.viewer.get(base, params={"cursor": "!!garbage"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_cursor"
    r = team.viewer.get(base, params={"type": "not_a_type"})
    assert r.status_code == 422 and r.json()["details"][0]["loc"][:2] == ["query", "type"]

    detail = team.viewer.get(f"{base}/{seeded[0]}").json()
    assert detail["before"]["field"]["amount_minor"] == 1900
    assert detail["after"]["field"]["amount_minor"] == 2900
    assert detail["after"]["field"]["evidence_location"]
    assert detail["source_url"].endswith("/acme/pricing") and detail["competitor_name"] == "Acme"
