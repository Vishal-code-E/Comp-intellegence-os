"""Request IDs, access lines, metrics, heartbeats, error tracking and browser errors."""

from __future__ import annotations

import json
import logging
import time
import uuid

import pytest
import sentry_sdk
from fastapi.testclient import TestClient

from comi_core import cache, error_tracking, heartbeat, logs, metrics
from comi_core.db import session_scope
from comi_core.models import Outbox
from comi_core.settings import Settings
from comi_api.main import app
from comi_worker import telemetry
from comi_worker.celery_app import app as celery_app, http_heartbeat

from .api_helpers import create_org, register

TOKEN = "test-metrics-token"


class FakeRedis:
    """The few commands metrics and heartbeats use."""

    def __init__(self):
        self.values: dict[str, str] = {}
        self.hashes: dict[str, dict[bytes, float]] = {}
        self.queues: dict[str, int] = {}
        self.down = False

    def _check(self):
        if self.down:
            raise ConnectionError("no redis")

    def ping(self):
        self._check()
        return True

    def get(self, key):
        self._check()
        return self.values.get(key)

    def set(self, key, value, ex):
        self._check()
        self.values[key] = value

    def llen(self, key):
        self._check()
        return self.queues.get(key, 0)

    def hgetall(self, key):
        self._check()
        return {k: str(v).encode() for k, v in self.hashes.get(key, {}).items()}

    def pipeline(self, transaction=True):
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, redis):
        self.redis, self.ops = redis, []

    def hincrbyfloat(self, key, field, amount):
        self.ops.append((key, field.encode(), amount))

    def execute(self):
        self.redis._check()
        for key, field, amount in self.ops:
            row = self.redis.hashes.setdefault(key, {})
            row[field] = row.get(field, 0.0) + amount


@pytest.fixture
def redis():
    fake = FakeRedis()
    cache.set_backend(fake)
    yield fake
    cache.set_backend(None)


@pytest.fixture
def measured(api, redis, monkeypatch):
    monkeypatch.setattr(api, "metrics_token", TOKEN)
    metrics._pending.clear()
    yield redis
    metrics._pending.clear()


@pytest.fixture
def crash():
    """A route that fails the way a bug would."""
    def boom():
        raise RuntimeError("secret detail")

    app.add_api_route("/v1/boom/{item_id}", boom)
    route = app.router.routes[-1]
    yield
    app.router.routes.remove(route)


@pytest.fixture
def reported():
    """Error events that would have been sent, with tracking on."""
    events: list[dict] = []

    class Capture(sentry_sdk.transport.Transport):
        def capture_envelope(self, envelope):
            events.extend(i.payload.json for i in envelope.items if i.type == "event")

    assert error_tracking.configure(
        Settings(sentry_dsn="https://key@errors.test/1", release="abc123"), "api", transport=Capture)
    yield events
    sentry_sdk.init()  # off again


def scrape() -> str:
    metrics.flush()
    r = TestClient(app).get("/metrics", headers={"authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200, r.text
    return r.text


def test_unhandled_error_is_logged_and_answered_with_the_request_id(api, crash, caplog):
    r = TestClient(app).get("/v1/boom/7", headers={"x-request-id": "req-9"})
    assert r.status_code == 500 and r.headers["x-request-id"] == "req-9"
    assert r.json()["code"] == "internal_error" and r.json()["request_id"] == "req-9"
    assert "secret detail" not in r.text
    record = next(x for x in caplog.records if x.levelno == logging.ERROR)
    assert record.exc_info and "/v1/boom/{item_id}" in record.getMessage()


def test_access_line_has_route_org_and_duration_but_no_polling_noise(api, redis, caplog):
    owner = register(label="owner")
    org = create_org(owner)
    with caplog.at_level(logging.INFO, logger="comi_api.main"):
        caplog.clear()
        owner.get(f"/v1/orgs/{org}/watches?status=all")
        TestClient(app).get("/v1/health")
    lines = [x for x in caplog.records if x.name == "comi_api.main"]
    assert len(lines) == 1
    entry = json.loads(logs.JsonFormatter().format(lines[0]))
    assert entry["route"] == "/v1/orgs/{org_id}/watches" and entry["status"] == 200
    assert entry["org_id"] == str(org) and entry["duration_ms"] > 0


def test_metrics_need_the_token(api, monkeypatch):
    client = TestClient(app)
    assert client.get("/metrics").status_code == 404
    monkeypatch.setattr(api, "metrics_token", TOKEN)
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"authorization": "Bearer wrong"}).status_code == 401


def test_nothing_is_collected_without_a_token(api):
    metrics._pending.clear()
    TestClient(app).get("/v1/health")
    assert not metrics._pending


def test_metrics_count_requests_by_route_template(measured):
    owner = register(label="owner")
    orgs = [create_org(owner), create_org(owner)]
    for org in orgs:
        owner.get(f"/v1/orgs/{org}/watches")
    TestClient(app).get(f"/no-such-page/{uuid.uuid4()}")
    TestClient(app).get("/v1/health/ready")
    text = scrape()
    assert 'comi_http_requests_total{method="GET",route="/v1/orgs/{org_id}/watches",status="200"} 2.0' in text
    assert 'route="unmatched",status="404"} 1.0' in text and "no-such-page" not in text
    assert "health" not in text  # polling must not dilute the error rate
    assert ('comi_http_request_duration_seconds_bucket{le="+Inf",method="GET",'
            'route="/v1/orgs/{org_id}/watches"} 2.0') in text


def test_histogram_buckets_are_cumulative(measured):
    for seconds in (0.2, 3, 9999):
        metrics.observe("comi_task_duration_seconds", seconds, task="t")
    text = scrape()
    assert 'comi_task_duration_seconds_bucket{le="0.1",task="t"} 0.0' in text
    assert 'comi_task_duration_seconds_bucket{le="0.5",task="t"} 1.0' in text
    assert 'comi_task_duration_seconds_bucket{le="600.0",task="t"} 2.0' in text
    assert 'comi_task_duration_seconds_bucket{le="+Inf",task="t"} 3.0' in text
    assert 'comi_task_duration_seconds_count{task="t"} 3.0' in text


def test_metrics_report_queues_heartbeats_and_backlog(measured):
    measured.queues["http"] = 12
    heartbeat.beat("scheduler")
    with session_scope() as db:
        db.add(Outbox(id=uuid.uuid4(), topic="t", dedup_key="dead", payload={}, status="dead"))
    text = scrape()
    assert 'comi_queue_depth{queue="http"} 12.0' in text
    assert 'comi_heartbeat_age_seconds{process="http_worker"} +Inf' in text
    assert 'comi_outbox_messages{status="dead"} 1.0' in text
    assert "comi_redis_up 1.0" in text and "comi_database_up 1.0" in text


def test_numbers_survive_a_redis_outage(measured):
    metrics.inc("comi_checks", outcome="succeeded")
    measured.down = True
    metrics.flush()
    r = TestClient(app).get("/metrics", headers={"authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and "comi_redis_up 0.0" in r.text and "comi_database_up 1.0" in r.text
    measured.down = False
    metrics.inc("comi_checks", outcome="succeeded")
    assert 'comi_checks_total{outcome="succeeded"} 2.0' in scrape()


def test_request_id_travels_to_the_task(api):
    token = logs.request_id.set("req-42")
    try:
        headers: dict = {}
        telemetry._on_publish(headers=headers)
        delayed = {"eta": "2030-01-01T00:00:00Z", telemetry.SENT_AT_HEADER: 1.0}
        telemetry._on_publish(headers=delayed)
    finally:
        logs.request_id.reset(token)
    assert headers[telemetry.REQUEST_ID_HEADER] == "req-42"
    assert abs(headers[telemetry.SENT_AT_HEADER] - time.time()) < 5
    assert telemetry.SENT_AT_HEADER not in delayed  # a retry delay is not queue time


def test_task_run_writes_heartbeat_metrics_and_a_log_line(measured, caplog):
    with caplog.at_level(logging.INFO, logger="comi_worker.telemetry"):
        http_heartbeat.apply()
    assert heartbeat.fresh("http_worker")
    assert 'comi_tasks_total{state="success",task="comi.http_heartbeat"} 1.0' in scrape()
    line = next(x for x in caplog.records if x.name == "comi_worker.telemetry")
    assert line.fields["state"] == "success"


def test_http_heartbeat_waits_in_the_check_queue():
    route = celery_app.amqp.router.route({}, "comi.http_heartbeat")
    assert route["queue"].name == "http"
    assert celery_app.conf.beat_schedule["http-heartbeat"]["options"]["expires"] == 300


def test_stale_heartbeats(redis):
    assert not heartbeat.fresh("scheduler")
    redis.values[heartbeat.key("scheduler")] = str(time.time() - 200)
    redis.values[heartbeat.key("http_worker")] = str(time.time() - 200)
    assert not heartbeat.fresh("scheduler") and heartbeat.fresh("http_worker")


def test_error_tracker_gets_the_bug_once_and_no_personal_data(api, crash, reported):
    client = TestClient(app, cookies={"comi_session": "cookie-value"})
    client.get("/v1/boom/7?token=invite-token", headers={
        "x-request-id": "req-77", "authorization": "Bearer header-value", "x-forwarded-for": "203.0.113.9"})
    sentry_sdk.flush()
    assert len(reported) == 1
    event = reported[0]
    assert event["exception"]["values"][-1]["type"] == "RuntimeError"
    assert event["tags"]["request_id"] == "req-77" and event["tags"]["service"] == "api"
    assert event["release"] == "abc123"
    sent = json.dumps(event)
    for private in ("cookie-value", "invite-token", "header-value", "203.0.113.9"):
        assert private not in sent
    assert all("vars" not in f for v in event["exception"]["values"] for f in v["stacktrace"]["frames"])


def test_error_tracking_is_off_without_a_dsn():
    assert error_tracking.configure(Settings(sentry_dsn=""), "api") is False


def test_browser_errors_are_logged_grouped_and_stripped_of_query(measured, reported, caplog):
    body = {"kind": "render", "message": "x is\nundefined", "stack": "at Page", "path": "/invites/accept?token=abc"}
    assert TestClient(app).post("/v1/client-errors", json=body).status_code == 204
    record = next(x for x in caplog.records if x.levelno == logging.ERROR)
    assert record.getMessage() == "browser: x is undefined" and record.fields["page"] == "/invites/accept"
    sentry_sdk.flush()
    assert reported[0]["fingerprint"] == ["browser", "browser: x is undefined"]
    assert "abc" not in json.dumps(reported[0]["extra"])
    assert 'comi_client_errors_total{kind="render"} 1.0' in scrape()


def test_browser_errors_are_rate_limited_and_bounded(api, monkeypatch):
    monkeypatch.setattr(api, "client_error_rate_per_ip", "2/minute")
    client = TestClient(app)
    body = {"kind": "script", "message": "boom", "path": "/"}
    assert client.post("/v1/client-errors", json={**body, "message": "x" * 501}).status_code == 422
    assert [client.post("/v1/client-errors", json=body).status_code for _ in range(3)] == [204, 204, 429]
