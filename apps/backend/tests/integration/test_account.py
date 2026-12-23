"""Account lifecycle: password reset and change, export, account and
workspace deletion, and in-app notifications."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from comi_core.db import session_scope
from comi_core.models import Invitation, Membership, Notification, Organization, Outbox, Subscription, User, Watch, utcnow
from comi_worker.inbox import fan_out

from .api_helpers import PASSWORD, add_member, create_org, new_client, outbox, register, seed_event

NEW_PASSWORD = "a brand new passphrase 42"


def _delete(user, path, body):
    return user.client.request("DELETE", path, json=body, headers={"x-csrf-token": user.csrf})


def _login(email, password):
    return new_client().post("/v1/auth/login", json={"email": email, "password": password})


def _reset_token(email):
    return [p for p in outbox("auth.password_reset") if p["to"] == email][-1]["token"]


# ------------------------------------------------------------- passwords


def test_password_reset_flow_is_single_use_and_ends_sessions(api):
    user = register()
    anon = new_client()
    assert anon.post("/v1/auth/password/forgot", json={"email": user.email}).status_code == 202
    mail = [p for p in outbox("auth.password_reset") if p["to"] == user.email][-1]
    assert "/reset-password?token=" in mail["text"] and mail["subject"].startswith("Reset")
    token = mail["token"]
    assert anon.post("/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}).status_code == 204
    # Old session ended, old password refused, new one works.
    assert user.get("/v1/auth/me").status_code == 401
    assert _login(user.email, PASSWORD).status_code == 401
    assert _login(user.email, NEW_PASSWORD).status_code == 200
    again = anon.post("/v1/auth/password/reset", json={"token": token, "password": "yet another passphrase"})
    assert again.status_code == 400 and again.json()["code"] == "invalid_token"
    assert any(p["to"] == user.email for p in outbox("auth.password_changed"))


def test_forgot_password_does_not_reveal_accounts(api):
    r = new_client().post("/v1/auth/password/forgot", json={"email": "nobody-here@example.com"})
    assert r.status_code == 202 and outbox("auth.password_reset") == []


def test_reset_rejects_tampered_token(api):
    r = new_client().post("/v1/auth/password/reset", json={"token": "garbage", "password": NEW_PASSWORD})
    assert r.status_code == 400


def test_change_password_keeps_this_session_only(api):
    user = register()
    other = new_client()
    assert other.post("/v1/auth/login", json={"email": user.email, "password": PASSWORD}).status_code == 200
    wrong = user.post("/v1/auth/password/change", json={"current_password": "nope", "new_password": NEW_PASSWORD})
    assert wrong.status_code == 403
    ok = user.post("/v1/auth/password/change", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert ok.status_code == 204
    assert user.get("/v1/auth/me").status_code == 200
    assert other.get("/v1/auth/me").status_code == 401
    assert _login(user.email, NEW_PASSWORD).status_code == 200


def test_verification_and_invite_outbox_rows_are_complete_emails(api):
    owner = register()
    org = create_org(owner, seats=3)
    verify = [p for p in outbox("auth.verify_email") if p["email"] == owner.email][-1]
    assert verify["to"] == owner.email and "/verify-email?token=" in verify["html"]
    owner.post(f"/v1/orgs/{org}/invites", json={"email": "invitee@example.com", "role": "viewer"})
    invite = outbox("invite.created")[-1]
    assert invite["to"] == "invitee@example.com" and "Acme Intelligence" in invite["subject"]


# ------------------------------------------------------- export, deletion


def test_export_contains_personal_data(api):
    owner = register()
    create_org(owner)
    body = owner.get("/v1/auth/me/export").json()
    assert body["profile"]["email"] == owner.email
    assert body["memberships"][0]["role"] == "owner" and body["sessions"]
    assert any(e["action"] == "auth.registered" for e in body["audit_events"])
    assert body["audit_events_total"] == len(body["audit_events"])
    assert body["saved_changes"] == body["notifications"] == body["support_messages"] == body["invitations"] == []


def test_export_has_saved_changes_notifications_messages_and_invitations(api, dispatched, fixture_server):
    owner = register()
    org = create_org(owner, seats=3)
    member = add_member(owner, org, "analyst")
    comp = owner.post(f"/v1/orgs/{org}/competitors", json={"name": "Rival", "website": fixture_server.base_url}).json()["id"]
    watch = owner.post(f"/v1/orgs/{org}/watches", json={
        "competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"}).json()["id"]
    delivery, _event = seed_event(org, watch)
    assert member.client.put(f"/v1/orgs/{org}/saved/{delivery}", headers={"x-csrf-token": member.csrf}).is_success
    _queue("event.delivered", org, {"watch_id": watch, "event_type": "plan_added", "field_key": "team|month|USD||seat"})
    with session_scope() as db:
        fan_out(db, utcnow() + timedelta(seconds=1))
    contact = {"name": "Mem Ber", "email": member.email, "topic": "product", "message": "How do I export this?"}
    assert new_client().post("/v1/contact", json=contact).status_code == 202

    body = member.get("/v1/auth/me/export").json()
    [saved] = body["saved_changes"]
    assert saved["competitor"] == "Rival" and saved["title"] == "Pro plan increased by 53% ($19 to $29)"
    assert [n["title"] for n in body["notifications"]] == ["Rival: Team plan added"]
    assert body["support_messages"][0]["message"] == "How do I export this?"
    assert [(i["org_name"], i["status"]) for i in body["invitations"]] == [("Acme Intelligence", "accepted")]
    assert owner.get("/v1/auth/me/export").json()["saved_changes"] == []  # personal, not the workspace's
    # A former member keeps their own data but not the workspace's.
    assert owner.delete(f"/v1/orgs/{org}/members/{member.id}").status_code == 204
    body = member.get("/v1/auth/me/export").json()
    assert body["saved_changes"] == body["notifications"] == [] and body["memberships"][0]["status"] == "removed"


def test_unverified_address_gives_no_access_to_its_owners_data(api):
    owner = register()
    org = create_org(owner, seats=3)
    owner.post(f"/v1/orgs/{org}/invites", json={"email": "victim@example.com", "role": "viewer"})
    new_client().post("/v1/contact", json={"name": "V", "email": "victim@example.com", "topic": "product",
                                           "message": "a private question"})
    squatter = register(email="victim@example.com", verify=False)
    body = squatter.get("/v1/auth/me/export").json()
    assert body["invitations"] == body["support_messages"] == []
    assert _delete(squatter, "/v1/auth/me", {"confirm_email": squatter.email, "password": PASSWORD}).status_code == 204
    assert [i["status"] for i in owner.get(f"/v1/orgs/{org}/invites").json()] == ["pending"]
    assert outbox("invite.created")[-1]["to"] == "victim@example.com"


def test_deletion_erases_the_address_from_emails_and_invitations(api):
    owner = register()
    org = create_org(owner, seats=3)
    member = add_member(owner, org, "viewer")
    email = member.email
    assert _delete(member, "/v1/auth/me", {"confirm_email": email, "password": PASSWORD}).status_code == 204
    with session_scope() as db:
        left = {o.topic for o in db.scalars(select(Outbox)) if email in str(o.payload)}
        assert left == {"auth.account_deleted"}
        assert email not in db.scalars(select(Invitation.email)).all()


def test_delete_account_anonymizes_and_deletes_solo_workspace(api):
    owner = register()
    org = create_org(owner)
    mismatch = _delete(owner, "/v1/auth/me", {"confirm_email": "other@example.com", "password": PASSWORD})
    assert mismatch.status_code == 422
    bad_pw = _delete(owner, "/v1/auth/me", {"confirm_email": owner.email, "password": "wrong"})
    assert bad_pw.status_code == 403
    r = _delete(owner, "/v1/auth/me", {"confirm_email": owner.email, "password": PASSWORD})
    assert r.status_code == 204
    assert owner.get("/v1/auth/me").status_code == 401
    assert _login(owner.email, PASSWORD).status_code == 401
    with session_scope() as db:
        user = db.get(User, uuid.UUID(owner.id))
        assert user.status == "deleted" and user.email.endswith("@deleted.invalid") and user.password_hash is None
        assert db.get(Organization, uuid.UUID(org)).status == "deleted"
    # The address can sign up again.
    assert register(email=owner.email).email == owner.email


def test_sole_owner_of_shared_workspace_cannot_delete_account(api):
    owner = register()
    org = create_org(owner, seats=3)
    viewer = add_member(owner, org, "viewer")
    r = _delete(owner, "/v1/auth/me", {"confirm_email": owner.email, "password": PASSWORD})
    assert r.status_code == 409 and r.json()["code"] == "sole_owner"
    assert r.json()["details"]["workspaces"][0]["org_id"] == org
    # A plain member can leave by deleting their account; the workspace stays.
    assert _delete(viewer, "/v1/auth/me", {"confirm_email": viewer.email, "password": PASSWORD}).status_code == 204
    with session_scope() as db:
        assert db.get(Organization, uuid.UUID(org)).status == "active"
        m = db.execute(select(Membership).where(Membership.user_id == uuid.UUID(viewer.id))).scalar_one()
        assert m.status == "removed"


def test_paid_workspace_must_cancel_first(api):
    owner = register()
    org = create_org(owner)
    with session_scope() as db:
        db.execute(update(Subscription).where(Subscription.org_id == uuid.UUID(org))
                   .values(provider_subscription_id="sub_live_test", status="active"))
    r = _delete(owner, f"/v1/orgs/{org}", {"confirm_name": "Acme Intelligence"})
    assert r.status_code == 409 and r.json()["code"] == "subscription_active"


def test_owner_deletes_workspace(api):
    owner = register()
    org = create_org(owner, seats=3)
    admin = add_member(owner, org, "admin")
    assert _delete(admin, f"/v1/orgs/{org}", {"confirm_name": "Acme Intelligence"}).status_code == 403
    assert _delete(owner, f"/v1/orgs/{org}", {"confirm_name": "wrong"}).status_code == 422
    assert _delete(owner, f"/v1/orgs/{org}", {"confirm_name": "Acme Intelligence"}).status_code == 204
    assert owner.get(f"/v1/orgs/{org}/inbox").status_code == 404
    assert all(m["org_id"] != org for m in owner.get("/v1/auth/me").json()["memberships"])
    with session_scope() as db:
        assert all(w.status == "archived" for w in db.scalars(select(Watch).where(Watch.org_id == uuid.UUID(org))))


# ---------------------------------------------------------- notifications


def _queue(topic, org, payload, key=None):
    with session_scope() as db:
        db.add(Outbox(id=uuid.uuid4(), topic=topic, dedup_key=key or f"t:{uuid.uuid4()}",
                      payload={"org_id": org, **payload}))


def test_outbox_events_become_notifications(api):
    owner = register()
    org = create_org(owner, seats=3)
    viewer = add_member(owner, org, "viewer")
    _queue("event.delivered", org, {"watch_id": str(uuid.uuid4()), "event_id": str(uuid.uuid4()),
                                    "event_type": "price_increase", "field_key": "pro|month|USD||seat",
                                    "old": {"amount_minor": 1900, "currency": "USD"},
                                    "new": {"amount_minor": 2900, "currency": "USD"}})
    _queue("usage.alert", org, {"threshold_pct": 90, "used": 90, "limit": 100})
    with session_scope() as db:
        created = fan_out(db, utcnow() + timedelta(seconds=1))
    assert created == 3  # change to both members, usage alert to the owner only
    with session_scope() as db:
        assert {r.status for r in db.scalars(select(Outbox).where(Outbox.topic.in_(
            ("event.delivered", "usage.alert"))))} == {"sent"}
        assert fan_out(db, utcnow() + timedelta(seconds=1)) == 0  # idempotent

    mine = owner.get(f"/v1/orgs/{org}/inbox").json()
    assert mine["unread"] == 2 and {n["kind"] for n in mine["items"]} == {"change", "usage"}
    change = next(n for n in mine["items"] if n["kind"] == "change")
    assert change["link"].startswith(f"/orgs/{org}/feed/")
    theirs = viewer.get(f"/v1/orgs/{org}/inbox").json()
    assert theirs["unread"] == 1 and theirs["items"][0]["kind"] == "change"

    assert owner.post(f"/v1/orgs/{org}/inbox/read", json={"ids": [change["id"]]}).status_code == 204
    assert owner.get(f"/v1/orgs/{org}/inbox").json()["unread"] == 1
    assert owner.post(f"/v1/orgs/{org}/inbox/read", json={}).status_code == 204
    assert owner.get(f"/v1/orgs/{org}/inbox?unread_only=true").json() == {"items": [], "unread": 0}
    # Marking someone else's notification does nothing.
    viewer.post(f"/v1/orgs/{org}/inbox/read", json={"ids": [change["id"]]})
    assert viewer.get(f"/v1/orgs/{org}/inbox").json()["unread"] == 1


def test_inbox_is_private_to_org_members(api):
    owner = register()
    org = create_org(owner)
    outsider = register()
    assert outsider.get(f"/v1/orgs/{org}/inbox").status_code == 404


def test_relay_skips_rows_that_are_not_emails(api):
    from comi_worker.outbox import LogSender, relay

    owner = register()
    org = create_org(owner)
    _queue("usage.alert", org, {"threshold_pct": 70})
    with session_scope() as db:
        relay(db, LogSender(), utcnow() + timedelta(seconds=1))
    with session_scope() as db:
        row = db.scalars(select(Outbox).where(Outbox.topic == "usage.alert")).one()
        assert row.status == "pending"  # left for the in-app fan-out
        assert db.scalars(select(Notification)).all() == []


def test_transfer_ownership_then_delete_account(api):
    owner = register()
    org = create_org(owner, seats=3)
    analyst = add_member(owner, org, "analyst")
    assert analyst.post(f"/v1/orgs/{org}/transfer-ownership", json={"user_id": owner.id}).status_code == 403
    assert owner.post(f"/v1/orgs/{org}/transfer-ownership", json={"user_id": owner.id}).status_code == 422
    assert owner.post(f"/v1/orgs/{org}/transfer-ownership", json={"user_id": analyst.id}).status_code == 204
    roles = {m["org_id"]: m["role"] for m in owner.get("/v1/auth/me").json()["memberships"]}
    assert roles[org] == "admin"
    assert {m["org_id"]: m["role"] for m in analyst.get("/v1/auth/me").json()["memberships"]}[org] == "owner"
    assert _delete(owner, "/v1/auth/me", {"confirm_email": owner.email, "password": PASSWORD}).status_code == 204
    with session_scope() as db:
        assert db.get(Organization, uuid.UUID(org)).status == "active"


# ----------------------------------------------------------------- emails


class Recorder:
    def __init__(self):
        self.sent = []

    def send(self, topic, payload):
        self.sent.append((topic, payload))


def _relay(team_email="team@compeior.test", sender=None):
    from comi_worker.outbox import relay

    sender = sender or Recorder()
    with session_scope() as db:
        relay(db, sender, utcnow() + timedelta(seconds=1), team_email=team_email)
    return sender.sent if isinstance(sender, Recorder) else None


def test_usage_and_billing_notices_are_emailed_to_managers(api):
    owner = register()
    org = create_org(owner, seats=3)
    viewer = add_member(owner, org, "viewer")
    _queue("billing.payment_failed", org, {"grace_until": "2026-12-30"})
    with session_scope() as db:
        fan_out(db, utcnow() + timedelta(seconds=1))
        fan_out(db, utcnow() + timedelta(seconds=2))
    [(topic, m)] = [x for x in _relay() if x[0].startswith("notice.")]
    assert topic == "notice.billing.payment_failed" and m["to"] == owner.email != viewer.email
    assert m["subject"] == "Acme Intelligence: A payment failed" and f"/orgs/{org}/billing" in m["text"]


def test_team_messages_wait_for_an_address_then_arrive(api):
    owner = register()
    org = create_org(owner)
    new_client().post("/v1/contact", json={"name": "Ann <b>", "email": "ann@example.com", "topic": "product",
                                           "message": "Do you support EUR?"})
    _queue("billing.dispute_updated", org, {"dispute": "dp_1", "status": "needs_response", "reason": "fraudulent",
                                            "amount_minor": 4900, "currency": "USD"})
    _queue("billing.duplicate_subscription", org, {"existing": "sub_1", "other": "sub_2"})
    _queue("admin.cost_alert", org, {"plan": "starter", "cycle": "2026-12-01", "cycle_cost_usd": "12.00", "share": 0.41,
                                     "threshold_pct": 20, "monthly_price_minor": 2900})
    team = {"support.contact", "billing.dispute_updated", "billing.duplicate_subscription", "admin.cost_alert"}
    assert not team & {t for t, _ in _relay(team_email="")}
    got = {t: m for t, m in _relay()}
    assert set(got) == team and {m["to"] for m in got.values()} == {"team@compeior.test"}
    contact = got["support.contact"]
    assert contact["reply_to"] == "ann@example.com" and "Do you support EUR?" in contact["text"]
    assert "Ann &lt;b&gt;" in contact["html"] and "Ann <b>" not in contact["html"]
    assert "$49" in got["billing.dispute_updated"]["text"] and "41%" in got["admin.cost_alert"]["text"]
    assert _relay() == []


def test_relay_stops_early_when_the_provider_is_down(api):
    for i in range(6):
        with session_scope() as db:
            db.add(Outbox(id=uuid.uuid4(), topic="t", dedup_key=f"k{i}", payload={"to": "a@b.test"}))

    class Down:
        calls = 0

        def send(self, topic, payload):
            self.calls += 1
            raise ConnectionError("down")

    down = Down()
    _relay(sender=down)
    with session_scope() as db:
        assert down.calls == 3 and sorted(db.scalars(select(Outbox.attempts))) == [0, 0, 0, 1, 1, 1]


def test_relay_keeps_what_was_sent_before_a_crash(api):
    for i in range(2):
        with session_scope() as db:
            db.add(Outbox(id=uuid.uuid4(), topic="t", dedup_key=f"k{i}", payload={"to": "a@b.test"}))

    class Killed(BaseException):
        pass

    class Crashes(Recorder):
        def send(self, topic, payload):
            if self.sent:
                raise Killed
            super().send(topic, payload)

    with pytest.raises(Killed):
        _relay(sender=Crashes())
    with session_scope() as db:
        assert sorted(db.scalars(select(Outbox.status))) == ["pending", "sent"]
