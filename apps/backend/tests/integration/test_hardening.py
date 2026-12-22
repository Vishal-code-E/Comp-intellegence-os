"""Outbox retries, retention pruning, the analyze cache and readiness."""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from comi_core import cache
from comi_core.db import session_scope
from comi_core.models import AuthSession, BillingEvent, IdempotencyKey, Outbox, User, utcnow
from comi_core.settings import Settings
from comi_api.main import app
from comi_worker.outbox import relay
from comi_worker.retention import prune

from .api_helpers import add_member, create_org, register


class FlakySender:
    def __init__(self, fail_times: int) -> None:
        self.fail_times = fail_times
        self.sent: list[str] = []

    def send(self, topic, payload):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("provider down")
        self.sent.append(topic)


def _outbox(db, topic="invite.created"):
    row = Outbox(id=uuid.uuid4(), topic=topic, dedup_key=f"t:{uuid.uuid4()}", payload={"to": "a@b.test"})
    db.add(row)
    db.flush()
    return row.id


def test_relay_retries_with_backoff_then_sends(session):
    with session_scope() as db:
        rid = _outbox(db)
    now = utcnow() + timedelta(seconds=1)
    sender = FlakySender(fail_times=1)
    with session_scope() as db:
        assert relay(db, sender, now) == 0
    with session_scope() as db:
        row = db.get(Outbox, rid)
        assert row.status == "pending" and row.attempts == 1 and row.available_at > now
        assert relay(db, sender, now) == 0  # not due yet
    with session_scope() as db:
        assert relay(db, sender, now + timedelta(minutes=5)) == 1
    with session_scope() as db:
        assert db.get(Outbox, rid).status == "sent" and sender.sent == ["invite.created"]


def test_relay_marks_dead_after_max_attempts(session):
    with session_scope() as db:
        rid = _outbox(db)
    with session_scope() as db:
        relay(db, FlakySender(fail_times=99), utcnow() + timedelta(seconds=1), max_attempts=1)
    with session_scope() as db:
        assert db.get(Outbox, rid).status == "dead"


def test_prune_removes_only_expired_rows(session, settings):
    now = utcnow()
    owner = register(label="owner")  # noqa: F841 - creates a user and a live session
    with session_scope() as db:
        user_id = db.execute(select(User.id)).scalars().first()
        db.add(AuthSession(id=uuid.uuid4(), user_id=user_id, token_hash=uuid.uuid4().hex * 2,
                           csrf_token="x", method="password", expires_at=now - timedelta(days=60)))
        db.add(IdempotencyKey(id=uuid.uuid4(), user_id=user_id, key="k", method="POST", path="/x",
                              request_hash="h", created_at=now - timedelta(days=5)))
        sent = Outbox(id=uuid.uuid4(), topic="t", dedup_key="old", payload={}, status="sent",
                      created_at=now - timedelta(days=90))
        pending = Outbox(id=uuid.uuid4(), topic="t", dedup_key="old-pending", payload={},
                         created_at=now - timedelta(days=90))
        hook = {"provider": "stripe", "event_type": "invoice.paid", "payload": {"customer_email": "a@b.co"},
                "received_at": now - timedelta(days=120)}
        handled = BillingEvent(id=uuid.uuid4(), provider_event_id="evt_1", status="processed", **hook)
        failed = BillingEvent(id=uuid.uuid4(), provider_event_id="evt_2", status="failed", **hook)
        db.add_all([sent, pending, handled, failed])
    with session_scope() as db:
        counts = prune(db, now, settings)
    assert counts["auth_sessions"] == 1 and counts["idempotency_keys"] == 1 and counts["outbox"] == 1
    with session_scope() as db:
        assert db.execute(select(AuthSession)).scalars().all()  # the live session stays
        assert db.get(Outbox, pending.id) is not None
        assert db.get(BillingEvent, handled.id).payload is None  # the row stays, the personal data goes
        assert db.get(BillingEvent, failed.id).payload is not None  # still to be retried


class DictCache:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.ttl: dict[str, int] = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex):
        self.data[key] = value
        self.ttl[key] = ex

    def ping(self):
        return True


def test_analyze_cache_hit_skips_fetch_and_rate_limit(api, fixture_server, monkeypatch):
    monkeypatch.setattr(api, "analyze_rate_per_org", "1/hour")
    monkeypatch.setattr(api, "analyze_cache_ttl_s", 900)
    store = DictCache()
    cache.set_backend(store)
    try:
        owner = register(label="owner")
        org = create_org(owner, seats=2)
        viewer = add_member(owner, org, "viewer")
        url = f"{fixture_server.base_url}/acme/pricing"
        first = owner.post(f"/v1/orgs/{org}/analyze", json={"input": url})
        assert first.status_code == 200 and first.json()["status"] == "complete"
        assert list(store.ttl.values()) == [900]
        # Same input again (another member, same org): served from cache despite the 1/hour limit.
        again = viewer.post(f"/v1/orgs/{org}/analyze", json={"input": f"  {url}/ "})
        assert again.status_code == 200 and again.json() == first.json()
        # Robots-blocked results are not cached: the limit applies again.
        blocked = owner.post(f"/v1/orgs/{org}/analyze", json={"input": f"{fixture_server.base_url}/private/pricing"})
        assert blocked.status_code == 429
    finally:
        cache.set_backend(None)


def test_readiness_reports_each_dependency(api):
    store = DictCache()
    cache.set_backend(store)
    try:
        client = TestClient(app)
        r = client.get("/v1/health/ready")
        assert r.status_code == 503
        assert r.json()["checks"] == {"database": "ok", "redis": "ok", "scheduler": "stale",
                                      "http_worker": "stale"}
        import time

        store.data["comi:heartbeat:scheduler"] = str(time.time())
        r = client.get("/v1/health/ready")  # scheduling works, but nothing takes checks off the queue
        assert r.status_code == 503 and r.json()["checks"]["http_worker"] == "stale"
        store.data["comi:heartbeat:http_worker"] = str(time.time())
        r = client.get("/v1/health/ready")
        assert r.status_code == 200 and r.json()["status"] == "ok"
        assert r.headers["x-content-type-options"] == "nosniff" and "max-age" in r.headers["strict-transport-security"]
    finally:
        cache.set_backend(None)


def test_readiness_when_redis_is_down(api):
    class Down:
        def ping(self):
            raise ConnectionError("no redis")

    cache.set_backend(Down())  # type: ignore[arg-type]
    try:
        r = TestClient(app).get("/v1/health/ready")
        assert r.status_code == 503 and r.json()["checks"]["redis"] == "down"
    finally:
        cache.set_backend(None)


def test_settings_defaults_are_development():
    assert Settings().env == "development"
