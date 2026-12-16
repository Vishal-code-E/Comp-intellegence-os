import pytest
from fastapi.testclient import TestClient

from comi_api.main import app

from .helpers import control

H = {"x-admin-token": "test-admin-token"}


@pytest.fixture
def client(settings, session):
    settings.inline_checks = True
    yield TestClient(app)
    settings.inline_checks = False


def test_health(client):
    r = client.get("/v1/health")
    assert r.status_code == 200 and "x-request-id" in r.headers


def test_admin_routes_require_token(client):
    assert client.get("/v1/research/sources").status_code == 403
    assert client.get("/v1/research/sources", headers={"x-admin-token": "wrong"}).status_code == 403


def test_unsafe_url_returns_structured_error(client):
    r = client.post("/v1/research/sources", json={"url": "http://10.0.0.1/pricing"}, headers=H)
    assert r.status_code == 422 and r.json()["code"] == "non_public_address"


def test_register_check_and_read_back(client, fixture_server, tmp_path, settings):
    settings.evidence_dir = str(tmp_path)
    r = client.post("/v1/research/sources", json={"url": f"{fixture_server.base_url}/acme/pricing"}, headers=H)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    first = client.post(f"/v1/research/sources/{sid}/checks", headers=H).json()
    assert first["status"] == "succeeded" and first["baseline_set"]
    control(fixture_server, scenario="acme", version="v2")
    client.post(f"/v1/research/sources/{sid}/checks", headers=H)
    client.post(f"/v1/research/sources/{sid}/checks", headers=H)
    events = client.get(f"/v1/research/sources/{sid}/events", headers=H).json()
    assert [(e["event_type"], e["confirmation_state"]) for e in events] == [("price_increase", "confirmed")]
    obs = client.get(f"/v1/research/sources/{sid}/observations", headers=H).json()
    assert obs[0]["fields"] and obs[0]["fields"][0]["evidence_location"]
    costs = client.get("/v1/admin/costs", headers=H).json()
    assert costs[0]["runs"] == 3
