"""End-to-end monitoring slice against the deterministic fixture server
(spec Section 10 critical acceptance tests, collection subset)."""

import pytest
from sqlalchemy import func, select

from comi_core.models import (
    ChangeEvent, Delivery, ExtractedField, FetchRun, Observation, Outbox, PublicSource, ResourceLedger, Watch,
)
from comi_worker.pipeline import register_source, run_check
from comi_worker.safety import UnsafeURLError

from .helpers import control, make_org, make_watch, stats


def check(session, source, slot, fetcher, robots, evidence, watches=()):
    return run_check(session, source.id, slot, fetcher, robots, evidence, served_watch_ids=[w.id for w in watches])


def count(session, model, *where):
    return session.execute(select(func.count()).select_from(model).where(*where)).scalar_one()


def test_register_source_approves_and_dedups(session, fixture_server, robots):
    url = f"{fixture_server.base_url}/acme/pricing?utm_campaign=x"
    a = register_source(session, url, robots)
    b = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    session.commit()
    assert a.id == b.id
    assert a.policy_status == "approved"
    assert a.canonical_url == f"{fixture_server.base_url}/acme/pricing"


def test_robots_disallow_registers_stopped_source(session, fixture_server, robots):
    src = register_source(session, f"{fixture_server.base_url}/private/pricing", robots)
    assert src.policy_status == "disallowed"
    assert src.health_status == "stopped"


def test_robots_5xx_means_disallow(session, fixture_server, robots):
    control(fixture_server, robots_status=503)
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    assert src.policy_status == "disallowed"


def test_unsafe_url_rejected_at_registration(session, robots):
    with pytest.raises(UnsafeURLError):
        register_source(session, "http://169.254.169.254/latest/meta-data/", robots)


def test_baseline_then_price_change_confirmed_and_delivered_once(session, fixture_server, fetcher, robots, evidence):
    org = make_org(session)
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    w = make_watch(session, org, src)
    session.commit()

    first = check(session, src, "s1", fetcher, robots, evidence, [w])
    assert first.status == "succeeded" and first.baseline_set
    assert first.events_created == []  # initial capture is baseline only
    session.refresh(w)
    assert w.status == "active"

    # Unchanged content -> 304 via ETag, no new observation, no event
    second = check(session, src, "s2", fetcher, robots, evidence, [w])
    assert second.status == "not_modified"
    assert count(session, Observation) == 1

    # Price change, first sighting -> pending candidate, not delivered
    control(fixture_server, scenario="acme", version="v2")
    third = check(session, src, "s3", fetcher, robots, evidence, [w])
    assert len(third.events_created) == 1 and third.events_confirmed == []
    assert count(session, Delivery) == 0

    # Second sighting (cosmetic-only variant v3) confirms the same change
    control(fixture_server, scenario="acme", version="v3")
    fourth = check(session, src, "s4", fetcher, robots, evidence, [w])
    assert fourth.events_confirmed == third.events_created
    event = session.get(ChangeEvent, third.events_created[0])
    assert event.event_type == "price_increase"
    assert event.old_value["amount_minor"] == 2900 and event.new_value["amount_minor"] == 3500
    assert count(session, Delivery) == 1
    assert count(session, Outbox) == 1

    # Re-running / re-checking never re-delivers
    check(session, src, "s5", fetcher, robots, evidence, [w])
    check(session, src, "s4", fetcher, robots, evidence, [w])  # duplicate slot
    assert count(session, Delivery) == 1
    session.refresh(src)
    assert src.baseline_observation_id == fourth.observation_id


def test_flap_back_produces_no_event(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    session.commit()
    check(session, src, "a", fetcher, robots, evidence)
    control(fixture_server, scenario="acme", version="v2")
    pending = check(session, src, "b", fetcher, robots, evidence)
    control(fixture_server, scenario="acme", version="v1")
    check(session, src, "c", fetcher, robots, evidence)
    ev = session.get(ChangeEvent, pending.events_created[0])
    assert ev.confirmation_state == "dismissed"


def test_empty_extraction_is_health_issue_and_preserves_baseline(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    session.commit()
    base = check(session, src, "a", fetcher, robots, evidence)
    control(fixture_server, scenario="acme", version="empty")
    res = check(session, src, "b", fetcher, robots, evidence)
    res2 = check(session, src, "c", fetcher, robots, evidence)
    session.refresh(src)
    # The "empty" page is a bare JavaScript shell, so it is routed to the
    # renderer; none is configured here. Either way: not a successful check.
    assert res.note == "render_unavailable" and not res.successful
    assert res2.events_created == []
    assert src.health_status == "degraded"
    assert src.baseline_observation_id == base.observation_id
    assert count(session, ChangeEvent) == 0


def test_plan_removal_requires_confirmation(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    session.commit()
    control(fixture_server, scenario="acme", version="v2")
    check(session, src, "a", fetcher, robots, evidence)
    control(fixture_server, scenario="acme", version="v4")
    r1 = check(session, src, "b", fetcher, robots, evidence)
    kinds = sorted(session.get(ChangeEvent, e).event_type for e in r1.events_created)
    assert kinds == ["plan_added", "plan_removed"]
    assert r1.events_confirmed == []


def test_redirect_to_internal_ip_rejected_without_connecting(session, fixture_server, fetcher, robots, evidence):
    org = make_org(session)
    src = register_source(session, f"{fixture_server.base_url}/redirect-internal", robots)
    w = make_watch(session, org, src)
    session.commit()
    res = check(session, src, "a", fetcher, robots, evidence, [w])
    session.refresh(src)
    session.refresh(w)
    assert res.status == "rejected"
    assert src.policy_status == "unsupported" and src.health_status == "stopped"
    assert w.status == "blocked"
    assert count(session, ChangeEvent) == 0


def test_blocked_source_stops_without_bypass(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/blocked/pricing", robots)
    session.commit()
    res = check(session, src, "a", fetcher, robots, evidence)
    assert res.status == "blocked"
    assert stats(fixture_server)["/blocked/pricing"] == 1  # no retry, no evasion
    again = check(session, src, "b", fetcher, robots, evidence)
    assert again.status == "disallowed"
    assert stats(fixture_server)["/blocked/pricing"] == 1


def test_transient_failures_retry_then_succeed(session, fixture_server, fetcher, robots, evidence):
    control(fixture_server, flaky=2)
    src = register_source(session, f"{fixture_server.base_url}/flaky/pricing", robots)
    session.commit()
    res = check(session, src, "a", fetcher, robots, evidence)
    assert res.status == "succeeded" and res.fetch_attempts == 3
    run = session.get(FetchRun, res.run_id)
    assert run.http_requests == 3


def test_failures_open_circuit_and_emit_no_events(session, fixture_server, fetcher, robots, evidence):
    control(fixture_server, flaky=100)
    src = register_source(session, f"{fixture_server.base_url}/flaky/pricing", robots)
    session.commit()
    for slot in ("a", "b", "c"):
        assert check(session, src, slot, fetcher, robots, evidence).status == "failed"
    session.refresh(src)
    assert src.health_status == "failing" and src.circuit_open_until is not None
    before = stats(fixture_server)["/flaky/pricing"]
    res = check(session, src, "d", fetcher, robots, evidence)
    assert res.note == "circuit_open"
    assert stats(fixture_server)["/flaky/pricing"] == before
    assert count(session, ChangeEvent) == 0


def test_oversized_response_bounded(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/huge", robots)
    session.commit()
    res = check(session, src, "a", fetcher, robots, evidence)
    assert res.status == "failed"
    assert "exceeds" in session.get(FetchRun, res.run_id).error


def test_observations_are_immutable(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/acme/pricing", robots)
    session.commit()
    res = check(session, src, "a", fetcher, robots, evidence)
    obs = session.get(Observation, res.observation_id)
    obs.parser_version = "tampered"
    with pytest.raises(Exception, match="append-only"):
        session.commit()
    session.rollback()


def test_resource_ledger_records_costs(session, fixture_server, fetcher, robots, evidence):
    src = register_source(session, f"{fixture_server.base_url}/jsonld/pricing", robots)
    session.commit()
    res = check(session, src, "a", fetcher, robots, evidence)
    resources = {r.resource for r in session.execute(
        select(ResourceLedger).where(ResourceLedger.fetch_run_id == res.run_id)).scalars()}
    assert {"http_request", "bytes_in"} <= resources
    run = session.get(FetchRun, res.run_id)
    assert run.estimated_cost_usd > 0
    fields = session.execute(select(ExtractedField).where(ExtractedField.observation_id == res.observation_id)).scalars().all()
    assert {f.currency for f in fields} == {"EUR"}
