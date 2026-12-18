"""Paste-and-analyze: POST /v1/orgs/{id}/analyze for links, names and pasted
text, with tenancy, robots, address safety, billing and rate limits."""

from __future__ import annotations

import uuid

from sqlalchemy import update

from comi_core.db import session_scope
from comi_core.models import Subscription

from .api_helpers import add_member, create_org, new_client, register


def _org_with_viewer():
    owner = register(label="owner")
    org = create_org(owner, seats=2)
    return owner, org, add_member(owner, org, "viewer")


def test_viewer_analyzes_a_pricing_link(api, fixture_server):
    _owner, org, viewer = _org_with_viewer()
    url = f"{fixture_server.base_url}/acme/pricing"
    r = viewer.post(f"/v1/orgs/{org}/analyze", json={"input": url})
    body = r.json()
    assert r.status_code == 200, body
    assert body["input_kind"] == "url" and body["status"] == "complete" and body["can_track"]
    assert body["source_url"] == url and body["website"] == fixture_server.base_url
    assert body["competitor_name"] == "127.0.0.1"
    assert [p["name"] for p in body["plans"]] == ["Free", "Team", "Pro", "Enterprise"]
    assert "Has a free plan" in body["highlights"]


def test_outsiders_get_404(api):
    _owner, org, _viewer = _org_with_viewer()
    outsider = register(label="outsider")
    r = outsider.post(f"/v1/orgs/{org}/analyze", json={"input": "Pro\n$29 / month"})
    assert r.status_code == 404


def test_signed_out_is_refused(api):
    _owner, org, _viewer = _org_with_viewer()
    r = new_client().post(f"/v1/orgs/{org}/analyze", json={"input": "Pro\n$29 / month"})
    assert r.status_code == 401


def test_robots_disallowed_page_is_blocked(api, fixture_server):
    _owner, org, viewer = _org_with_viewer()
    body = viewer.post(f"/v1/orgs/{org}/analyze",
                       json={"input": f"{fixture_server.base_url}/private/pricing"}).json()
    assert body["status"] == "blocked" and not body["plans"] and not body["can_track"]
    assert "paste its text" in body["message"]


def test_internal_address_is_invalid(api):
    _owner, org, viewer = _org_with_viewer()
    body = viewer.post(f"/v1/orgs/{org}/analyze", json={"input": "http://10.0.0.1/pricing"}).json()
    assert body["status"] == "invalid" and not body["plans"] and not body["can_track"]
    assert body["warnings"] and "10.0.0.1" in body["warnings"][0]


def test_pasted_text_and_html(api):
    _owner, org, viewer = _org_with_viewer()
    text = viewer.post(f"/v1/orgs/{org}/analyze",
                       json={"input": "Basic\n$9 / month\n\nPlus\n$19 per user / month\n14-day free trial"}).json()
    assert text["input_kind"] == "text" and [p["name"] for p in text["plans"]] == ["Basic", "Plus"]
    assert "Charges per user on at least one plan" in text["highlights"]
    assert "Free trial: 14 days" in text["highlights"]
    assert not text["can_track"] and text["source_url"] is None
    html = viewer.post(f"/v1/orgs/{org}/analyze", json={
        "input": '<div class="plan"><h3>Solo</h3><p class="price">$5 / month</p></div>'}).json()
    assert html["input_kind"] == "html" and [p["name"] for p in html["plans"]] == ["Solo"]


def test_name_with_no_matching_site(api):
    _owner, org, viewer = _org_with_viewer()
    body = viewer.post(f"/v1/orgs/{org}/analyze", json={"input": "zq9x unlikely name"}).json()
    assert body["input_kind"] == "name" and body["status"] == "not_found"
    assert body["competitor_name"] == "zq9x unlikely name"


def test_only_links_and_names_count_toward_the_rate_limit(api, fixture_server, monkeypatch):
    monkeypatch.setattr(api, "analyze_rate_per_org", "1/hour")
    _owner, org, viewer = _org_with_viewer()
    url = f"{fixture_server.base_url}/acme/pricing"
    assert viewer.post(f"/v1/orgs/{org}/analyze", json={"input": url}).status_code == 200
    r = viewer.post(f"/v1/orgs/{org}/analyze", json={"input": url})
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    for _ in range(3):
        assert viewer.post(f"/v1/orgs/{org}/analyze", json={"input": "Pro\n$29 / month"}).status_code == 200


def test_billing_pause_stops_fetching_but_not_pasted_text(api, fixture_server):
    owner, org, _viewer = _org_with_viewer()
    with session_scope() as db:
        db.execute(update(Subscription).where(Subscription.org_id == uuid.UUID(org))
                   .values(provider_subscription_id="sub_test_paused", status="paused"))
    r = owner.post(f"/v1/orgs/{org}/analyze", json={"input": f"{fixture_server.base_url}/acme/pricing"})
    assert r.status_code == 409 and r.json()["code"] == "billing_paused"
    assert owner.post(f"/v1/orgs/{org}/analyze", json={"input": "Pro\n$29 / month"}).status_code == 200
