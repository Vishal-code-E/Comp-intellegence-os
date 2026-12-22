from functools import partial
from pathlib import Path

import httpx
from sqlalchemy import select

from comi_core.models import Entitlement, FetchRun, ResourceLedger, Watch, utcnow
from comi_worker import guardrails, plans, quota
from comi_worker.analyze import analyze
from comi_worker.fetch import SafeFetcher
from comi_worker.pipeline import register_source
from comi_worker.render import TIMEOUT_SECONDS, RenderResult
from comi_worker.render_check import render_for_analysis
from comi_worker.robots import RobotsPolicy
from comi_worker.scheduler import WorkItem, execute, plan_due

from .helpers import make_org, make_watch

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/sites"
PRICING = (FIXTURES / "acme/pricing.v1.html").read_bytes()
SHELL = b'<div id="root"></div><script src="/bundle.js"></script>'


def make_setup(session, settings, allowances):
    fetcher = SafeFetcher(settings, resolver=lambda *_: ["93.184.216.34"],
                          transport=httpx.MockTransport(lambda request: httpx.Response(
                              404 if request.url.path == "/robots.txt" else 200, content=SHELL,
                          )))
    robots = RobotsPolicy(fetcher)
    source = register_source(session, "https://vendor.example/pricing", robots)
    watches = []
    for allowance in allowances:
        org = make_org(session)
        session.add(Entitlement(org_id=org.id, metric=plans.BROWSER_SECONDS, limit_value=allowance,
                                source="plan", effective_from=utcnow()))
        watches.append(make_watch(session, org, source))
    session.commit()
    return fetcher, robots, source, watches


def test_render_is_shared_and_over_budget_tenant_is_excluded(session, settings, evidence):
    fetcher, robots, source, (allowed, denied, other_allowed) = make_setup(session, settings, [12, 11, 12])
    calls = []

    def renderer(result):
        calls.append(result)
        return RenderResult("rendered", PRICING, duration_ms=2_250, attempted=True)

    try:
        [item] = plan_due(session).items
        outcome = execute(session, item, fetcher, robots, evidence, renderer=renderer)
        assert outcome.successful and outcome.baseline_set
        assert outcome.skipped_watch_ids == [denied.id]
        assert len(calls) == 1
        assert session.get(Watch, allowed.id).rendered and session.get(Watch, other_allowed.id).rendered
        assert not denied.rendered and denied.render_status == "browser_seconds_exhausted"
        assert denied.status == "baseline_pending"
        run = session.get(FetchRun, outcome.run_id)
        render_run = session.get(FetchRun, run.render_run_id)
        assert (run.browser_ms, render_run.browser_ms) == (0, 2250)
        assert session.scalar(select(ResourceLedger).where(
            ResourceLedger.fetch_run_id == render_run.id, ResourceLedger.resource == "browser_ms",
        )).quantity == 2250
        for watch, expected in ((allowed, 3), (denied, 0), (other_allowed, 3)):
            cycle = plans.current_cycle(session, watch.org_id, utcnow())
            assert guardrails.browser_seconds_used(session, watch.org_id, cycle) == expected
            assert quota.used(session, watch.org_id, cycle.key) == bool(expected)
        assert execute(session, item, fetcher, robots, evidence, renderer=renderer).duplicate
        assert len(calls) == 1
    finally:
        fetcher.close()


def test_render_timeout_is_charged_and_preserves_baseline(session, settings, evidence):
    fetcher, robots, source, (watch,) = make_setup(session, settings, [TIMEOUT_SECONDS + 1])
    try:
        first = execute(
            session, WorkItem(source.id, "first", [watch.id]), fetcher, robots, evidence,
            renderer=lambda _: RenderResult("rendered", PRICING, duration_ms=1000, attempted=True),
        )
        baseline = source.baseline_observation_id
        assert baseline == first.observation_id
        timeout = execute(
            session, WorkItem(source.id, "timeout", [watch.id]), fetcher, robots, evidence,
            renderer=lambda _: RenderResult("render_timeout", duration_ms=TIMEOUT_SECONDS * 1000, attempted=True),
        )
        assert not timeout.successful and timeout.note == "render_timeout"
        assert watch.render_status == "render_timeout"
        assert source.baseline_observation_id == baseline
        assert source.latest_observation_id == baseline
        cycle = plans.current_cycle(session, watch.org_id, utcnow())
        assert guardrails.browser_seconds_used(session, watch.org_id, cycle) == TIMEOUT_SECONDS + 1

        def forbidden(_):
            raise AssertionError("budget exhaustion must prevent the browser call")

        denied = execute(
            session, WorkItem(source.id, "exhausted", [watch.id]), fetcher, robots, evidence, renderer=forbidden,
        )
        assert not denied.successful and watch.render_status == "browser_seconds_exhausted"
    finally:
        fetcher.close()


def test_rendered_page_without_prices_is_a_health_issue(session, settings, evidence):
    fetcher, robots, source, (watch,) = make_setup(session, settings, [TIMEOUT_SECONDS])
    try:
        outcome = execute(
            session, WorkItem(source.id, "empty", [watch.id]), fetcher, robots, evidence,
            renderer=lambda _: RenderResult("rendered", b"<html><body><p>Contact sales</p></body></html>",
                                            duration_ms=1500, attempted=True),
        )
        session.refresh(source)
        assert outcome.note == "extraction_empty" and not outcome.successful
        assert watch.render_status == "render_content_unavailable" and not watch.rendered
        assert watch.status == "baseline_pending" and source.baseline_observation_id is None
        assert source.health_status == "degraded"
        cycle = plans.current_cycle(session, watch.org_id, utcnow())
        # The logical check is not charged; the browser time that was used is.
        assert quota.used(session, watch.org_id, cycle.key) == 0
        assert guardrails.browser_seconds_used(session, watch.org_id, cycle) == 2
    finally:
        fetcher.close()


def test_analysis_renders_a_javascript_page_within_the_browser_budget(session, settings):
    org = make_org(session)
    session.add(Entitlement(org_id=org.id, metric=plans.BROWSER_SECONDS, limit_value=TIMEOUT_SECONDS + 1,
                            source="plan", effective_from=utcnow()))
    session.commit()
    fetcher = SafeFetcher(settings, resolver=lambda *_: ["93.184.216.34"], transport=httpx.MockTransport(
        lambda r: httpx.Response(404 if r.url.path == "/robots.txt" else 200, content=SHELL)))

    def used():
        return guardrails.browser_seconds_used(session, org.id, plans.current_cycle(session, org.id, utcnow()))

    def run(result):
        try:
            return analyze("https://vendor.example/pricing", fetcher,
                           renderer=partial(render_for_analysis, org.id, lambda _: result))
        finally:
            session.expire_all()

    try:
        busy = run(RenderResult("render_unavailable"))
        assert busy.status == "empty" and "JavaScript" in busy.message and used() == 0
        done = run(RenderResult("rendered", PRICING, duration_ms=2_250, attempted=True))
        assert done.can_track and done.plans[0].name == "Free" and used() == 3
        over = run(RenderResult("rendered", PRICING, duration_ms=1_000, attempted=True))
        assert not over.plans and any("browser_seconds_exhausted" in w for w in over.warnings) and used() == 3
    finally:
        fetcher.close()
