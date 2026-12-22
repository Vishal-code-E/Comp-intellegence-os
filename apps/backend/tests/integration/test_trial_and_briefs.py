"""Trial expiry, trial emails and the weekly brief email."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from comi_core.db import session_scope
from comi_core.models import AuditLog, ChangeEvent, Outbox, Subscription, User, Watch, utcnow
from comi_core.settings import get_settings
from comi_worker import lifecycle, scheduler
from comi_worker.briefs import event_title, next_send, queue_weekly_briefs, send_time
from comi_worker.outbox import LogSender, relay

from .api_helpers import add_member, create_org, outbox, register, seed_event

MONDAY = datetime(2026, 12, 21, 8, 5, tzinfo=timezone.utc)


def end_trial(org_id: str, ago: timedelta = timedelta(minutes=5)) -> None:
    with session_scope() as db:
        end = utcnow() - ago
        db.execute(update(Subscription).where(Subscription.org_id == uuid.UUID(org_id))
                   .values(current_period_start=end - timedelta(days=30), current_period_end=end))


def add_watch(owner, org_id, server) -> str:
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "Acme <Co>"}).json()["id"]
    r = owner.post(f"/v1/orgs/{org_id}/watches",
                   json={"competitor_id": comp, "url": f"{server.base_url}/acme/pricing"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture
def setting(monkeypatch):
    def change(**values):
        for k, v in values.items():
            monkeypatch.setattr(get_settings(), k, v)
    return change


# ------------------------------------------------------------------ trial


def test_expired_trial_pauses_checks_and_keeps_data(api, fixture_server):
    owner = register()
    org = create_org(owner)
    watch = add_watch(owner, org, fixture_server)
    billing = owner.get(f"/v1/orgs/{org}/subscription").json()["billing"]
    assert billing["state"] == "ok" and billing["trial_ends_at"]

    end_trial(org)
    sub = owner.get(f"/v1/orgs/{org}/subscription").json()
    assert (sub["billing"]["state"], sub["billing"]["state_reason"]) == ("paused", "trial_ended")
    r = owner.post(f"/v1/orgs/{org}/watches/{watch}/checks")
    assert r.status_code == 409 and r.json()["code"] == "billing_paused"
    link = {"input": f"{fixture_server.base_url}/acme/pricing"}
    assert owner.post(f"/v1/orgs/{org}/analyze", json=link).json()["code"] == "billing_paused"
    assert owner.get(f"/v1/orgs/{org}/watches/{watch}").json()["status"] == "paused"
    assert owner.get(f"/v1/orgs/{org}/events").status_code == 200
    with session_scope() as db:
        plan = scheduler.plan_due(db)
        assert plan.items == [] and plan.billing_paused == [uuid.UUID(watch)]

    # Subscribing (the provider links its subscription) resumes checks.
    with session_scope() as db:
        db.execute(update(Subscription).values(provider="stripe", provider_subscription_id="sub_1", status="active",
                                               current_period_end=utcnow() + timedelta(days=30)))
    billing = owner.get(f"/v1/orgs/{org}/subscription").json()["billing"]
    assert billing["state"] == "ok" and billing["trial_ends_at"] is None


def test_trial_end_is_recorded_and_emailed_once_per_end_date(api):
    owner = register()
    org = create_org(owner)
    end_trial(org)
    for _ in range(2):
        with session_scope() as db:
            lifecycle.roll_over_due(db, utcnow())
    [mail] = outbox("trial.ended")
    assert mail["to"] == owner.email and f"/orgs/{org}/billing" in mail["text"] and "<html>" in mail["html"]
    with session_scope() as db:
        assert len(db.scalars(select(AuditLog).where(AuditLog.action == "subscription.trial_ended")).all()) == 1
        sub = db.scalars(select(Subscription)).one()
        assert sub.current_period_end < utcnow()  # no new cycle
        # An operator extends the trial; it runs again and later ends again.
        sub.current_period_end = utcnow() + timedelta(days=5)
    assert owner.get(f"/v1/orgs/{org}/subscription").json()["billing"]["state"] == "ok"
    with session_scope() as db:
        assert lifecycle.end_trials(db, utcnow() + timedelta(days=6)) == 1
    assert len(outbox("trial.ended")) == 2


def test_trial_reminder(api, setting):
    owner = register()
    org = create_org(owner)
    with session_scope() as db:
        assert lifecycle.remind_trials(db, utcnow()) == 0  # 30 days left
    end_trial(org, ago=-timedelta(days=2))
    for expected in (1, 0):
        with session_scope() as db:
            assert lifecycle.remind_trials(db, utcnow()) == expected
    assert outbox("trial.ending")[0]["to"] == owner.email


def test_trials_roll_over_while_expiry_is_off(api, setting):
    setting(trial_expiry_enabled=False)
    owner = register()
    org = create_org(owner)
    end_trial(org)
    with session_scope() as db:
        assert lifecycle.roll_over_due(db, utcnow()) == 1
    billing = owner.get(f"/v1/orgs/{org}/subscription").json()["billing"]
    assert billing["state"] == "ok" and billing["trial_ends_at"] is None
    assert outbox("trial.ended") == []


# ----------------------------------------------------------- weekly brief


def test_send_time_is_monday_morning():
    assert send_time(MONDAY, 8) == MONDAY.replace(minute=0)
    assert send_time(MONDAY - timedelta(hours=1), 8) == MONDAY.replace(minute=0) - timedelta(days=7)
    assert next_send(MONDAY, 8) == MONDAY.replace(minute=0) + timedelta(days=7)


def test_event_titles():
    old, new = {"amount_minor": 1900, "currency": "USD"}, {"amount_minor": 2900, "currency": "USD"}
    assert event_title("price_increase", "pro|month|USD|-|flat", old, new) == "Pro plan increased by 53% ($19 to $29)"
    assert event_title("plan_added", "team-plus|month", None, new) == "Team plus plan added at $29"
    assert event_title("release", "x|2026-12-01", None, {"kind": "release", "title": "SSO"}) == "Released: SSO"
    assert event_title("feature_change", "x", {"kind": "section", "title": "Boards"}, None) == "Removed: Boards"
    assert event_title("feature_change", "page", {"kind": "page"}, {"kind": "page"}) == "Product page reworked"


@pytest.fixture
def workspace(api, fixture_server):
    owner = register()
    org = create_org(owner, "Pricing & Co", seats=5)
    watch = add_watch(owner, org, fixture_server)
    with session_scope() as db:  # the trial covers the fixed test dates
        db.execute(update(Subscription).values(current_period_start=MONDAY - timedelta(days=10),
                                               current_period_end=MONDAY + timedelta(days=20)))
    return owner, org, watch


def run(now=MONDAY):
    with session_scope() as db:
        return queue_weekly_briefs(db, now, get_settings())


def test_brief_covers_last_week_and_is_sent_once(workspace, caplog):
    owner, org, watch = workspace
    viewer = add_member(owner, org, "viewer")
    inside, _ = seed_event(org, watch, confirmed_at=datetime(2026, 12, 20, 23, 59, tzinfo=timezone.utc))
    seed_event(org, watch, confirmed_at=datetime(2026, 12, 13, 23, 59, tzinfo=timezone.utc))  # week before
    seed_event(org, watch, confirmed_at=datetime(2026, 12, 21, 0, 1, tzinfo=timezone.utc))  # this week
    assert run() == 2
    assert run(MONDAY + timedelta(hours=1)) == 0
    mails = {m["to"]: m for m in outbox("brief.weekly")}
    assert set(mails) == {owner.email, viewer.email}
    m = mails[viewer.email]
    assert m["subject"] == "1 competitor change this week: Pricing & Co"
    assert "1 confirmed change across 1 competitor, Dec 14 to Dec 20" in m["text"]
    assert "The week before had 1." in m["text"] and "Pro plan increased by 53% ($19 to $29)" in m["text"]
    assert f"/orgs/{org}/feed/{inside}" in m["text"] and f"/orgs/{org}/settings" in m["html"]
    assert "Acme &lt;Co&gt;" in m["html"] and "<Co>" not in m["html"]
    # The development sender prints a readable email and marks it sent.
    with caplog.at_level(logging.INFO), session_scope() as db:
        relay(db, LogSender(), utcnow() + timedelta(minutes=1))
        assert {r.status for r in db.scalars(select(Outbox).where(Outbox.topic == "brief.weekly"))} == {"sent"}
    assert "Subject: 1 competitor change this week" in caplog.text


def test_brief_is_not_sent_when_it_should_not_be(workspace, setting):
    owner, org, _watch = workspace
    assert run(MONDAY + timedelta(days=2)) == 0  # not Monday
    setting(outbox_sender="none")
    assert run() == 0  # no backlog of old briefs once a provider is connected
    prefs = f"/v1/orgs/{org}/notifications"
    assert owner.get(prefs).json()["delivery_available"] is False
    setting(outbox_sender="log")
    r = owner.patch(prefs, json={"weekly_brief": False})
    assert r.status_code == 200 and r.json()["weekly_brief"] is False and r.json()["delivery_available"]
    assert run() == 0
    owner.patch(prefs, json={"weekly_brief": True})
    with session_scope() as db:
        db.execute(update(User).values(email_verified_at=None))
    assert run() == 0
    with session_scope() as db:
        db.execute(update(User).values(email_verified_at=utcnow()))
        db.execute(update(Subscription).values(current_period_end=MONDAY - timedelta(days=1)))
    assert run() == 0  # trial over
    with session_scope() as db:
        db.execute(update(Subscription).values(current_period_end=MONDAY + timedelta(days=9)))
        db.execute(update(Watch).values(status="archived"))
    assert run() == 0  # nothing monitored


def test_quiet_week_says_so(workspace):
    assert run() == 1
    [m] = outbox("brief.weekly")
    assert m["subject"].startswith("No competitor changes") and "the 1 page you monitor" in m["text"]
    with session_scope() as db:
        assert db.scalars(select(ChangeEvent)).all() == []


def test_preference_is_per_member(workspace):
    owner, org, _watch = workspace
    viewer = add_member(owner, org, "viewer")
    viewer.patch(f"/v1/orgs/{org}/notifications", json={"weekly_brief": False})
    assert owner.get(f"/v1/orgs/{org}/notifications").json()["weekly_brief"] is True
    assert register().get(f"/v1/orgs/{org}/notifications").status_code == 404
    assert run() == 1 and outbox("brief.weekly")[0]["to"] == owner.email
