import uuid
from datetime import timedelta

import httpx
from sqlalchemy import select, update

from comi_api.routes import competitors
from comi_core.models import CostAllocation, DiscoveryJob, FetchRun, ResourceLedger, Watch, utcnow
from comi_worker.discovery import execute_discovery
from comi_worker.fetch import SafeFetcher

from .api_helpers import create_org, register


def test_discovery_is_tenant_scoped_and_does_not_activate_pages(api, session, monkeypatch, fixture_server):
    owner, outsider = register(), register()
    org, other_org = create_org(owner, active_pages=0), create_org(outsider)
    prefix = f"/v1/orgs/{org}/competitors"
    competitor = owner.post(prefix, {"name": "Vendor", "website": fixture_server.base_url}).json()["id"]
    url = f"{prefix}/{competitor}/discover"
    scheduled = []
    monkeypatch.setattr(competitors, "enqueue_discovery", scheduled.append)

    accepted = owner.post(url)
    assert accepted.status_code == 202
    job_id = uuid.UUID(accepted.json()["job_id"])
    assert scheduled == [job_id]
    assert owner.get(url).json()["status"] == "queued"
    assert owner.post(url).json()["job_id"] == str(job_id)
    assert outsider.get(url).status_code == 404
    assert outsider.post(f"/v1/orgs/{other_org}/competitors/{competitor}/discover").status_code == 404
    other = outsider.post(f"/v1/orgs/{other_org}/competitors", {
        "name": "Same vendor", "website": fixture_server.base_url,
    }).json()["id"]
    assert outsider.get(f"/v1/orgs/{other_org}/competitors/{other}/discover?job_id={job_id}").status_code == 404

    def serve(req):
        if req.url.path == "/pricing":
            return httpx.Response(200, html="<h1>Pricing</h1>")
        return httpx.Response(404)

    fetcher = SafeFetcher(api, transport=httpx.MockTransport(serve))
    try:
        assert execute_discovery(session, job_id, fetcher) == "completed"
        session.commit()
        assert execute_discovery(session, job_id, fetcher) == "completed"
        session.commit()
    finally:
        fetcher.close()
    result = owner.get(f"{url}?job_id={job_id}").json()
    assert result["candidates"][0]["page_type"] == "pricing"
    assert session.scalar(select(Watch.id)) is None
    job = session.get(DiscoveryJob, job_id)
    run = session.scalar(select(FetchRun).where(FetchRun.slot_key == f"discovery:{job_id}"))
    assert run.http_requests >= 1
    cost = session.scalar(select(CostAllocation).where(CostAllocation.fetch_run_id == run.id))
    assert cost.org_id == job.org_id
    assert session.scalar(select(ResourceLedger).where(
        ResourceLedger.fetch_run_id == run.id, ResourceLedger.resource == "http_request",
    )).quantity == run.http_requests

    approval = owner.post(f"/v1/orgs/{org}/watches", {
        "competitor_id": competitor, "url": result["candidates"][0]["url"], "interval_seconds": 86400,
    })
    assert approval.status_code == 409
    assert approval.json()["code"] == "active_pages_limit_reached"


def test_lost_jobs_are_replaced_and_new_crawls_are_rate_limited(api, session, monkeypatch, fixture_server):
    api.discovery_rate_per_org = "2/hour"
    owner = register()
    org = create_org(owner)
    competitor = owner.post(f"/v1/orgs/{org}/competitors",
                            {"name": "Vendor", "website": fixture_server.base_url}).json()["id"]
    url = f"/v1/orgs/{org}/competitors/{competitor}/discover"
    monkeypatch.setattr(competitors, "enqueue_discovery", lambda job_id: None)

    def age(job_id):
        session.execute(update(DiscoveryJob).where(DiscoveryJob.id == job_id)
                        .values(created_at=utcnow() - timedelta(minutes=11)))
        session.commit()

    first = owner.post(url).json()["job_id"]
    assert owner.post(url).json()["job_id"] == first  # still queued: same job, no new crawl
    age(first)
    second = owner.post(url).json()["job_id"]  # the lost job no longer blocks
    assert second != first
    lost = owner.get(f"{url}?job_id={first}").json()
    assert (lost["status"], lost["reason"]) == ("failed", "discovery_lost")
    age(second)
    limited = owner.post(url)
    assert limited.status_code == 429 and limited.json()["code"] == "rate_limited"


def test_inline_mode_runs_discovery_without_a_broker(api, session, fixture_server):
    api.inline_checks = True
    owner = register()
    org = create_org(owner)
    competitor = owner.post(f"/v1/orgs/{org}/competitors",
                            {"name": "Vendor", "website": fixture_server.base_url}).json()["id"]
    url = f"/v1/orgs/{org}/competitors/{competitor}/discover"
    accepted = owner.post(url)
    assert accepted.status_code == 202
    result = owner.get(f"{url}?job_id={accepted.json()['job_id']}").json()
    # Completed in-process. The fixture site has no homepage or sitemap, so
    # there is nothing to suggest (ranking is covered by the unit fixtures),
    # but the crawl is still recorded and charged.
    assert (result["status"], result["candidates"]) == ("completed", [])
    run = session.scalar(select(FetchRun).where(FetchRun.slot_key == f"discovery:{accepted.json()['job_id']}"))
    assert run.http_requests >= 1
