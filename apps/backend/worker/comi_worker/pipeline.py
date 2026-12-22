"""Monitoring pipeline (MON-01, MON-03 .. MON-08).

register_source: validate + normalize URL, vet destination, check robots,
    register a shared public source keyed by its compatible source key.
run_check: one physical fetch for (source, slot) under a lease, then
    extraction, immutable observation, baseline/confirmation logic, change
    events and once-per-watch deliveries via the transactional outbox.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_core.models import (
    AuditLog,
    ChangeEvent,
    Delivery,
    ExtractedField,
    FetchRun,
    Observation,
    Outbox,
    PublicSource,
    Watch,
    utcnow,
)
from comi_core.settings import Settings, get_settings
from comi_worker.diff import FieldSnapshot, canonical_hash
from comi_worker.evidence import EvidenceStore
from comi_worker.extract.adapters import ADAPTERS
from comi_worker.fetch import FetchResult, Outcome, SafeFetcher
from comi_worker.ledger import record_resources
from comi_worker.render import Renderer, RenderResult, needs_render, render_remotely
from comi_worker.render_check import previously_rendered, render_check
from comi_worker.robots import RobotsPolicy
from comi_worker.safety import UnsafeURLError, check_url

log = logging.getLogger(__name__)

LEASE_TTL = timedelta(minutes=5)
CIRCUIT_THRESHOLD = 3
ACTIVE_WATCH_STATES = ("active", "baseline_pending", "stale", "failed", "quota_exhausted")


def source_key(canonical_url: str, locale: str, region: str, render_profile: str, extractor: str) -> str:
    raw = "\x1f".join([canonical_url, locale, region, render_profile, extractor])
    return hashlib.sha256(raw.encode()).hexdigest()


# ------------------------------------------------------------- MON-01


def register_source(
    session: Session,
    url: str,
    robots: RobotsPolicy,
    *,
    locale: str = "",
    region: str = "",
    render_profile: str = "http",
    page_type: str = "pricing",
    settings: Settings | None = None,
) -> PublicSource:
    """Raises UnsafeURLError for unsafe URLs. Returns the (possibly existing)
    source with its policy decision recorded. The same URL watched as two page
    types is two sources: each has its own extractor and baseline."""
    version = ADAPTERS[page_type].version
    settings = settings or get_settings()
    vetted = check_url(url, robots.fetcher.resolver, settings.private_host_allowlist)
    canonical = vetted.url.url
    key = source_key(canonical, locale, region, render_profile, version)
    existing = session.execute(select(PublicSource).where(PublicSource.source_key == key)).scalar_one_or_none()
    if existing is not None and existing.policy_status != "pending":
        return existing
    decision = robots.check(canonical)
    if decision.allowed:
        policy, health = "approved", "unknown"
    else:
        policy, health = ("blocked" if decision.blocked else "disallowed"), "stopped"
    session.execute(
        insert(PublicSource)
        .values(
            id=uuid.uuid4(), source_key=key, canonical_url=canonical, host=vetted.url.host,
            locale=locale, region=region, render_profile=render_profile,
            extractor_version=version, adapter=page_type, policy_status=policy, policy_reason=decision.reason,
            robots_checked_at=utcnow(), health_status=health,
        )
        .on_conflict_do_update(
            index_elements=["source_key"],
            set_={"policy_status": policy, "policy_reason": decision.reason,
                  "robots_checked_at": utcnow(), "health_status": health},
        )
    )
    session.add(AuditLog(action="source.registered", target=canonical,
                         details={"policy_status": policy, "reason": decision.reason}))
    return session.execute(select(PublicSource).where(PublicSource.source_key == key)).scalar_one()


# ------------------------------------------------------------ run_check


@dataclass
class CheckOutcome:
    run_id: uuid.UUID
    status: str  # FetchRun.status
    duplicate: bool = False  # slot already handled by another run
    observation_id: uuid.UUID | None = None
    baseline_set: bool = False
    events_created: list[uuid.UUID] = field(default_factory=list)
    events_confirmed: list[uuid.UUID] = field(default_factory=list)
    deliveries: int = 0
    fetch_attempts: int = 1
    health: str | None = None
    note: str | None = None
    skipped_watch_ids: list[uuid.UUID] = field(default_factory=list)

    @property
    def successful(self) -> bool:
        """Successful eligible check for quota purposes."""
        return self.status in ("succeeded", "not_modified") and self.note != "extraction_empty"


def acquire_lease(session: Session, source_id: uuid.UUID, slot_key: str, owner: str) -> tuple[FetchRun, bool]:
    """Return (run, acquired). Unique (source, slot) prevents duplicate fetches;
    an expired lease can be taken over by another worker."""
    now = utcnow()
    inserted = session.execute(
        insert(FetchRun)
        .values(id=uuid.uuid4(), source_id=source_id, slot_key=slot_key, attempt=1, status="leased",
                lease_owner=owner, lease_expires_at=now + LEASE_TTL)
        .on_conflict_do_nothing(constraint="uq_fetch_runs_source_slot")
        .returning(FetchRun.id)
    ).scalar_one_or_none()
    if inserted is not None:
        return session.get(FetchRun, inserted), True
    run = session.execute(
        select(FetchRun).where(FetchRun.source_id == source_id, FetchRun.slot_key == slot_key).with_for_update()
    ).scalar_one()
    if run.status == "leased" and run.lease_expires_at is not None and run.lease_expires_at < now:
        run.attempt += 1
        run.lease_owner = owner
        run.lease_expires_at = now + LEASE_TTL
        return run, True
    return run, False


def run_check(
    session: Session,
    source_id: uuid.UUID,
    slot_key: str,
    fetcher: SafeFetcher,
    robots: RobotsPolicy,
    evidence: EvidenceStore,
    served_watch_ids: list[uuid.UUID] | None = None,
    owner: str = "worker",
    settings: Settings | None = None,
    renderer: Renderer | None = None,
) -> CheckOutcome:
    settings = settings or get_settings()
    watch_ids = served_watch_ids or []
    run, acquired = acquire_lease(session, source_id, slot_key, owner)
    session.commit()  # make the lease visible before doing network I/O
    if not acquired:
        outcome = CheckOutcome(run_id=run.id, status=run.status, duplicate=True, note=run.error)
        if outcome.successful:
            eligible = previously_rendered(session, run, watch_ids) if run.render_run_id else watch_ids
            outcome.skipped_watch_ids = sorted(set(watch_ids) - set(eligible))
            if run.render_run_id:
                _mark_rendered(session, eligible)
                session.execute(update(Watch).where(Watch.id.in_(outcome.skipped_watch_ids),
                                                     Watch.source_id == source_id,
                                                     Watch.render_status.is_(None))
                                .values(render_status="render_shared_slot_unavailable"))
            outcome.deliveries = _deliver(session, source_id, eligible)
        session.commit()
        return outcome

    source = session.get(PublicSource, source_id, with_for_update={"key_share": True})
    assert source is not None
    now = utcnow()

    if source.policy_status != "approved":
        return _finish(session, run, source, "disallowed", served_watch_ids, note=f"policy:{source.policy_status}")
    if source.circuit_open_until and source.circuit_open_until > now:
        return _finish(session, run, source, "failed", served_watch_ids, note="circuit_open")

    decision = robots.check(source.canonical_url)
    if not decision.allowed:
        source.policy_status = "blocked" if decision.blocked else "disallowed"
        source.policy_reason = decision.reason
        source.health_status = "stopped"
        source.robots_checked_at = now
        _set_watch_status(session, source.id, "blocked", decision.reason)
        return _finish(session, run, source, "disallowed", served_watch_ids, note=decision.reason)

    def allowed_redirect(url: str) -> bool:
        try:
            return robots.check(url).allowed
        except UnsafeURLError:
            return False

    result = fetcher.fetch(source.canonical_url, etag=source.etag, last_modified=source.last_modified,
                           allow_redirect=allowed_redirect)
    run.http_status = result.status_code
    run.bytes = result.bytes_read
    run.duration_ms = result.duration_ms
    run.http_requests = result.http_requests
    run.error = result.error
    record_resources(session, run, settings.rate_card_version)

    if result.outcome == Outcome.rejected:
        # e.g. redirect to an internal address: rejected without connecting; stop.
        source.policy_status = "unsupported"
        source.policy_reason = result.error
        source.health_status = "stopped"
        _set_watch_status(session, source.id, "blocked", result.error)
        return _finish(session, run, source, "rejected", served_watch_ids, result=result)
    if result.outcome == Outcome.blocked:
        source.policy_status = "blocked"
        source.policy_reason = result.error
        source.health_status = "stopped"
        _set_watch_status(session, source.id, "blocked", result.error)
        return _finish(session, run, source, "blocked", served_watch_ids, result=result)
    if result.outcome in (Outcome.failed, Outcome.not_found):
        _record_failure(source, now)
        return _finish(session, run, source, "failed", served_watch_ids, result=result)

    eligible = watch_ids
    if needs_render(result, ADAPTERS[source.adapter].extract):
        # These validators describe the static shell, whose 304 says nothing
        # about the content hydrated by JavaScript.
        source.etag = source.last_modified = None
        if renderer is None and not settings.renderer_socket:
            rendered = RenderResult("render_unavailable")
            session.execute(update(Watch).where(Watch.id.in_(watch_ids), Watch.source_id == source_id)
                            .values(render_status=rendered.status))
        else:
            rendered, eligible = render_check(
                session, run, source, watch_ids, result,
                renderer or (lambda initial: render_remotely(initial, settings)),
                settings.rate_card_version,
            )
        if rendered.status != "rendered":
            source.health_status = "degraded"
            return _finish(session, run, source, "failed", watch_ids, result=result, note=rendered.status)
        result = replace(result, body=rendered.html, headers={})
    else:
        session.execute(update(Watch).where(Watch.id.in_(watch_ids), Watch.source_id == source_id)
                        .values(render_status=None))

    # Success (200 or 304)
    source.consecutive_failures = 0
    source.circuit_open_until = None
    if not run.render_run_id:
        source.last_success_at = now
    if result.etag:
        source.etag = result.etag
    if result.last_modified:
        source.last_modified = result.last_modified

    if result.outcome == Outcome.not_modified:
        outcome = _finish(session, run, source, "not_modified", served_watch_ids, result=result, commit=False)
        if source.latest_observation_id:
            latest = session.get(Observation, source.latest_observation_id)
            if latest is not None:
                _evaluate(session, source, latest, outcome, settings)
        outcome.deliveries = _deliver(session, source.id, served_watch_ids or [])
        session.commit()
        return outcome

    observation, status = _observe(session, source, run, result, evidence)
    outcome = _finish(session, run, source, "succeeded", served_watch_ids, result=result, commit=False)
    outcome.skipped_watch_ids = sorted(set(watch_ids) - set(eligible))
    outcome.observation_id = observation.id
    if status == "empty":
        if run.render_run_id:
            session.execute(update(Watch).where(Watch.id.in_(eligible))
                            .values(render_status="render_content_unavailable"))
        source.health_status = "degraded"
        outcome.note = run.error = "extraction_empty"
        outcome.health = "degraded"
    else:
        if run.render_run_id:
            source.last_success_at = now
            _mark_rendered(session, eligible)
        source.health_status = "healthy"
        _evaluate(session, source, observation, outcome, settings, eligible if run.render_run_id else None)
    outcome.deliveries = _deliver(session, source.id, eligible)
    session.commit()
    return outcome


# ------------------------------------------------------------- helpers


def _record_failure(source: PublicSource, now: datetime) -> None:
    source.consecutive_failures += 1
    if source.consecutive_failures >= CIRCUIT_THRESHOLD:
        hours = min(24, 2 ** (source.consecutive_failures - CIRCUIT_THRESHOLD))
        source.circuit_open_until = now + timedelta(hours=hours)
        source.health_status = "failing"
    else:
        source.health_status = "degraded"


def _set_watch_status(session: Session, source_id: uuid.UUID, status: str, reason: str | None) -> None:
    session.execute(
        update(Watch)
        .where(Watch.source_id == source_id, Watch.status.in_(ACTIVE_WATCH_STATES))
        .values(status=status, status_reason=reason)
    )


def _mark_rendered(session: Session, watch_ids: list[uuid.UUID]) -> None:
    session.execute(update(Watch).where(Watch.id.in_(watch_ids))
                    .values(rendered=True, render_status="rendered"))


def _finish(
    session: Session,
    run: FetchRun,
    source: PublicSource,
    status: str,
    served_watch_ids: list[uuid.UUID] | None,
    *,
    result: FetchResult | None = None,
    note: str | None = None,
    commit: bool = True,
) -> CheckOutcome:
    run.status = status
    run.finished_at = utcnow()
    run.lease_expires_at = None
    if note and not run.error:
        run.error = note
    outcome = CheckOutcome(
        run_id=run.id, status=status, fetch_attempts=result.attempts if result else 0,
        health=source.health_status, note=note,
    )
    if commit:
        session.commit()
    return outcome


def _observe(
    session: Session, source: PublicSource, run: FetchRun, result: FetchResult, evidence: EvidenceStore
) -> tuple[Observation, str]:
    extraction = ADAPTERS[source.adapter].extract(result.body)
    snapshots = [
        FieldSnapshot(f.field_key, f.plan_key, f.normalized(), f.confidence, f.method) for f in extraction.fields
    ]
    normalized_hash = canonical_hash(snapshots)
    content_hash = hashlib.sha256(result.body).hexdigest()
    latest = session.get(Observation, source.latest_observation_id) if source.latest_observation_id else None
    store_evidence = latest is None or latest.normalized_hash != normalized_hash or source.baseline_observation_id is None
    obs = Observation(
        id=uuid.uuid4(), source_id=source.id, fetch_run_id=run.id, content_hash=content_hash,
        normalized_hash=normalized_hash, parser_version=extraction.parser_version,
        status=extraction.status, field_count=len(extraction.fields),
        evidence_ref=evidence.put(result.body) if store_evidence else (latest.evidence_ref if latest else None),
    )
    session.add(obs)
    session.flush()
    for f in extraction.fields:
        session.add(ExtractedField(
            observation_id=obs.id, field_key=f.field_key, plan_key=f.plan_key, plan_name=f.plan_name,
            raw_value=f.raw_value, amount_minor=f.amount_minor, currency=f.currency,
            billing_period=f.billing_period, pricing_unit=f.pricing_unit, region=f.region,
            normalized=f.normalized(), confidence=Decimal(str(f.confidence)),
            evidence_location=f.evidence_location, method=f.method,
        ))
    if extraction.warnings:
        log.info("extraction warnings for %s: %s", source.canonical_url, extraction.warnings)
    source.latest_observation_id = obs.id
    session.flush()
    return obs, extraction.status


def _snapshots(session: Session, observation_id: uuid.UUID) -> list[FieldSnapshot]:
    rows = session.execute(select(ExtractedField).where(ExtractedField.observation_id == observation_id)).scalars()
    return [FieldSnapshot(r.field_key, r.plan_key, r.normalized, float(r.confidence), r.method) for r in rows]


def _pending_events(session: Session, source_id: uuid.UUID) -> list[ChangeEvent]:
    return list(session.execute(
        select(ChangeEvent).where(ChangeEvent.source_id == source_id, ChangeEvent.confirmation_state == "pending")
    ).scalars())


def _evaluate(
    session: Session, source: PublicSource, obs: Observation, outcome: CheckOutcome, settings: Settings,
    eligible_watch_ids: list[uuid.UUID] | None = None,
) -> None:
    """Baseline / confirmation state machine (MON-06, MON-07)."""
    now = utcnow()
    if obs.status == "empty":
        return
    if source.baseline_observation_id is None:
        source.baseline_observation_id = obs.id
        outcome.baseline_set = True
    pending = update(Watch).where(Watch.source_id == source.id, Watch.status == "baseline_pending")
    if eligible_watch_ids is not None:
        pending = pending.where(Watch.id.in_(eligible_watch_ids))
    session.execute(pending.values(status="active", status_reason=None))
    if outcome.baseline_set:
        return
    baseline = session.get(Observation, source.baseline_observation_id)
    assert baseline is not None

    if baseline.parser_version != obs.parser_version:
        # Parser drift: never diff across incompatible parser versions.
        for ev in _pending_events(session, source.id):
            ev.confirmation_state = "dismissed"
        source.baseline_observation_id = obs.id
        source.candidate_hash, source.candidate_count = None, 0
        session.add(AuditLog(action="source.parser_drift_rebaseline", target=str(source.id),
                             details={"from": baseline.parser_version, "to": obs.parser_version}))
        return

    if obs.normalized_hash == baseline.normalized_hash:
        for ev in _pending_events(session, source.id):
            ev.confirmation_state = "dismissed"  # flapped back: no event
        source.candidate_hash, source.candidate_count = None, 0
        return

    adapter = ADAPTERS[source.adapter]
    if adapter.per_item:
        _confirm_items(session, source, baseline, obs, outcome, settings, now)
        return

    if source.candidate_hash == obs.normalized_hash:
        source.candidate_count += 1
        pending = _pending_events(session, source.id)
        for ev in pending:
            ev.confirmations = source.candidate_count
            ev.last_seen_observation_id = obs.id
    else:
        for ev in _pending_events(session, source.id):
            ev.confirmation_state = "dismissed"
        session.flush()
        changes = adapter.compare(_snapshots(session, baseline.id), _snapshots(session, obs.id), obs.status)
        pending = []
        for ch in changes:
            ev = ChangeEvent(
                source_id=source.id, old_observation_id=baseline.id, new_observation_id=obs.id,
                last_seen_observation_id=obs.id, event_type=ch.event_type, field_key=ch.field_key,
                old_value=ch.old_value, new_value=ch.new_value,
                confidence=Decimal(str(round(ch.confidence, 3))), confirmations=1,
            )
            session.add(ev)
            pending.append(ev)
        session.flush()
        outcome.events_created = [e.id for e in pending]
        source.candidate_hash, source.candidate_count = obs.normalized_hash, 1

    if source.candidate_count >= settings.confirmations_required:
        for ev in pending:
            ev.confirmation_state = "confirmed"
            ev.confirmed_at = now
        outcome.events_confirmed = [e.id for e in pending]
        if pending or obs.status == "complete":
            # Advance the verified baseline. Partial observations without
            # events never replace a valid baseline.
            source.baseline_observation_id = obs.id
            source.candidate_hash, source.candidate_count = None, 0


def _signature(event_type: str, field_key: str, new_value: dict | None) -> str:
    return json.dumps([event_type, field_key, new_value], sort_keys=True)


def _confirm_items(
    session: Session, source: PublicSource, baseline: Observation, obs: Observation, outcome: CheckOutcome,
    settings: Settings, now: datetime,
) -> None:
    """Confirm each change by itself. A changelog that gains an entry between
    every two checks never shows the same page twice, so waiting for two
    identical observations would never confirm anything.

    The baseline moves once nothing is left to confirm. Until then, changes
    already confirmed against it are skipped, so each is reported once."""
    done = {
        _signature(e.event_type, e.field_key, e.new_value) for e in session.execute(
            select(ChangeEvent).where(ChangeEvent.source_id == source.id, ChangeEvent.confirmation_state == "confirmed",
                                      ChangeEvent.old_observation_id == baseline.id)).scalars()
    }
    changes = {
        sig: ch for ch in ADAPTERS[source.adapter].compare(
            _snapshots(session, baseline.id), _snapshots(session, obs.id), obs.status)
        if (sig := _signature(ch.event_type, ch.field_key, ch.new_value)) not in done
    }
    pending = {_signature(e.event_type, e.field_key, e.new_value): e for e in _pending_events(session, source.id)}
    for sig, ev in pending.items():
        if sig not in changes:
            ev.confirmation_state = "dismissed"
    session.flush()  # frees the one-pending-event-per-field index
    events = []
    for sig, ch in changes.items():
        ev = pending.get(sig)
        if ev is not None:
            ev.confirmations += 1
            ev.last_seen_observation_id = obs.id
        else:
            ev = ChangeEvent(
                source_id=source.id, old_observation_id=baseline.id, new_observation_id=obs.id,
                last_seen_observation_id=obs.id, event_type=ch.event_type, field_key=ch.field_key,
                old_value=ch.old_value, new_value=ch.new_value,
                confidence=Decimal(str(round(ch.confidence, 3))), confirmations=1,
            )
            session.add(ev)
            session.flush()
            outcome.events_created.append(ev.id)
        events.append(ev)
    for ev in events:
        if ev.confirmations >= settings.confirmations_required:
            ev.confirmation_state, ev.confirmed_at = "confirmed", now
            outcome.events_confirmed.append(ev.id)
    if obs.status == "complete" and len(outcome.events_confirmed) == len(events):
        source.baseline_observation_id = obs.id


def _deliver(session: Session, source_id: uuid.UUID, watch_ids: list[uuid.UUID]) -> int:
    """MON-08: deliver confirmed events once per watch, only to watches served
    by this check (a slower plan does not get faster alerts)."""
    if not watch_ids:
        return 0
    session.flush()
    watches = session.execute(
        select(Watch).where(Watch.id.in_(watch_ids), Watch.source_id == source_id, Watch.status == "active")
    ).scalars().all()
    count = 0
    for watch in watches:
        events = session.execute(
            select(ChangeEvent).where(
                ChangeEvent.source_id == source_id,
                ChangeEvent.confirmation_state == "confirmed",
                ChangeEvent.confirmed_at >= watch.created_at,
            )
        ).scalars().all()
        for ev in events:
            delivery_id = session.execute(
                insert(Delivery)
                .values(id=uuid.uuid4(), org_id=watch.org_id, watch_id=watch.id, event_id=ev.id, status="pending")
                .on_conflict_do_nothing(constraint="uq_deliveries_watch_event")
                .returning(Delivery.id)
            ).scalar_one_or_none()
            if delivery_id is None:
                continue
            count += 1
            session.execute(
                insert(Outbox)
                .values(
                    id=uuid.uuid4(), topic="event.delivered", dedup_key=f"delivery:{watch.id}:{ev.id}",
                    payload={
                        "delivery_id": str(delivery_id), "org_id": str(watch.org_id),
                        "watch_id": str(watch.id), "event_id": str(ev.id), "event_type": ev.event_type,
                        "field_key": ev.field_key, "old": ev.old_value, "new": ev.new_value,
                        "confidence": str(ev.confidence),
                        "first_seen_at": ev.first_seen_at.isoformat() if ev.first_seen_at else None,
                        "confirmed_at": ev.confirmed_at.isoformat() if ev.confirmed_at else None,
                    },
                )
                .on_conflict_do_nothing(index_elements=["dedup_key"])
            )
    return count
