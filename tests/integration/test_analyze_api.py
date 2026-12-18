import pytest
from fastapi.testclient import TestClient

from comi_api.main import app

H = {"x-admin-token": "test-admin-token"}


@pytest.fixture
def client(settings, session):
    settings.inline_checks = True
    yield TestClient(app)
    settings.inline_checks = False


def test_analyze_requires_token(client):
    assert client.post("/v1/analyze", json={"input": "acme.com"}).status_code == 403


def test_analyze_url(client, fixture_server):
    r = client.post("/v1/analyze", json={"input": f"{fixture_server.base_url}/acme/pricing"}, headers=H)
    body = r.json()
    assert r.status_code == 200, body
    assert body["input_kind"] == "url" and body["status"] == "complete" and body["can_track"]
    assert [p["name"] for p in body["plans"]] == ["Free", "Team", "Pro", "Enterprise"]
    assert "Has a free plan" in body["highlights"]


def test_analyze_respects_robots(client, fixture_server):
    r = client.post("/v1/analyze", json={"input": f"{fixture_server.base_url}/private/pricing"}, headers=H)
    body = r.json()
    assert body["status"] == "blocked" and not body["plans"] and not body["can_track"]


def test_analyze_rejects_internal_address(client):
    body = client.post("/v1/analyze", json={"input": "http://10.0.0.1/pricing"}, headers=H).json()
    assert body["status"] == "invalid"


def test_analyze_pasted_text(client):
    body = client.post("/v1/analyze", json={"input": "Pro\n$29 / month\n\nTeam\n$99 / month"}, headers=H).json()
    assert body["input_kind"] == "text" and len(body["plans"]) == 2 and not body["can_track"]


def test_track_after_analyze(client, fixture_server, tmp_path, settings):
    settings.evidence_dir = str(tmp_path)
    url = f"{fixture_server.base_url}/acme/pricing"
    r = client.post("/v1/analyze/track", json={"url": url}, headers=H)
    body = r.json()
    assert r.status_code == 201, body
    assert body["tracking"] and body["check"]["baseline_set"]
    again = client.post("/v1/analyze/track", json={"url": url}, headers=H).json()
    assert again["tracking"] and again["check"] is None and again["message"].startswith("Already tracking")
