"""API. Tenant routes (orgs, watches, events per Section 08) depend on
DEV-01 authentication and are not implemented yet. This prototype exposes
health plus privileged research/admin routes guarded by a shared token."""

from __future__ import annotations

import hmac
import statistics
import uuid
from collections.abc import Iterator

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from comi_contracts.api import (
    AnalysisOut, AnalyzeIn, CheckOut, CostRow, EventOut, FieldOut, ObservationOut, SourceCreate, SourceOut,
    TrackIn, TrackOut,
)
from comi_core.db import session_factory
from comi_core.models import ChangeEvent, ExtractedField, FetchRun, Observation, PublicSource
from comi_core.settings import get_settings
from comi_worker.safety import UnsafeURLError

app = FastAPI(title="Comi API", version="0.1.0")


@app.middleware("http")
async def request_id(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.request_id = rid
    response: Response = await call_next(request)
    response.headers["x-request-id"] = rid
    return response


def get_session() -> Iterator[Session]:
    session = session_factory()()
    try:
        yield session
    finally:
        session.close()


def require_admin(x_admin_token: str = Header(default="")) -> None:
    expected = get_settings().admin_token
    if not expected:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "admin routes disabled")
    if not hmac.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def _collectors():
    from comi_worker.fetch import SafeFetcher
    from comi_worker.robots import RobotsPolicy

    fetcher = SafeFetcher(get_settings())
    return fetcher, RobotsPolicy(fetcher)


@app.get("/v1/health")
def health(session: Session = Depends(get_session)) -> dict[str, str]:
    session.execute(text("select 1"))
    return {"status": "ok"}


admin = [Depends(require_admin)]


@app.post("/v1/research/sources", response_model=SourceOut, status_code=201, dependencies=admin)
def create_source(body: SourceCreate, session: Session = Depends(get_session)):
    from comi_worker.pipeline import register_source

    fetcher, robots = _collectors()
    try:
        source = register_source(session, body.url, robots, locale=body.locale, region=body.region)
        session.commit()
    except UnsafeURLError as exc:
        return JSONResponse(status_code=422, content={"code": exc.reason, "message": str(exc)})
    finally:
        fetcher.close()
    return source


@app.get("/v1/research/sources", response_model=list[SourceOut], dependencies=admin)
def list_sources(session: Session = Depends(get_session)):
    return session.execute(select(PublicSource).order_by(PublicSource.created_at.desc())).scalars().all()


def _source_or_404(session: Session, source_id: uuid.UUID) -> PublicSource:
    source = session.get(PublicSource, source_id)
    if source is None:
        raise HTTPException(404, "not found")
    return source


@app.post("/v1/research/sources/{source_id}/checks", response_model=CheckOut, status_code=202,
          dependencies=admin)
def manual_check(source_id: uuid.UUID, session: Session = Depends(get_session)):
    _source_or_404(session, source_id)
    check = _start_check(session, source_id)
    if isinstance(check, CheckOut):
        return check
    return JSONResponse(status_code=202, content=check)


def _start_check(session: Session, source_id: uuid.UUID) -> CheckOut | dict[str, str]:
    """Runs a check inline (dev/tests) or queues it; returns the result or the job ids."""
    slot = f"manual:{uuid.uuid4().hex}"
    settings = get_settings()
    if settings.inline_checks:
        from comi_worker.evidence import LocalEvidenceStore
        from comi_worker.pipeline import run_check

        fetcher, robots = _collectors()
        try:
            o = run_check(session, source_id, slot, fetcher, robots, LocalEvidenceStore(settings.evidence_dir))
        finally:
            fetcher.close()
        return CheckOut(run_id=o.run_id, status=o.status, duplicate=o.duplicate, observation_id=o.observation_id,
                        baseline_set=o.baseline_set, events_created=o.events_created,
                        events_confirmed=o.events_confirmed, note=o.note)
    from comi_worker.celery_app import fetch_source

    job = fetch_source.delay(str(source_id), slot, [], [])
    return {"job_id": job.id, "slot_key": slot}


# ------------------------------------------------------ one-box analysis
# Paste a link, a name or the pricing text; get plans back; optionally track.
# Guarded by the admin token like the other prototype routes; the web app
# calls them server-side so the token never reaches the browser.


@app.post("/v1/analyze", response_model=AnalysisOut, dependencies=admin)
def analyze_input(body: AnalyzeIn):
    from comi_worker.analyze import analyze

    fetcher, robots = _collectors()
    try:
        return analyze(body.input, fetcher, robots).to_dict()
    finally:
        fetcher.close()


@app.post("/v1/analyze/track", response_model=TrackOut, status_code=201, dependencies=admin)
def track(body: TrackIn, session: Session = Depends(get_session)):
    from comi_worker.pipeline import register_source

    fetcher, robots = _collectors()
    try:
        source = register_source(session, body.url, robots)
        session.commit()
    except UnsafeURLError as exc:
        return JSONResponse(status_code=422, content={"code": exc.reason, "message": str(exc)})
    finally:
        fetcher.close()
    if source.policy_status != "approved":
        return TrackOut(source=SourceOut.model_validate(source), tracking=False,
                        message="This site does not allow automated checks, so it can't be tracked.")
    if source.baseline_observation_id is not None:
        return TrackOut(source=SourceOut.model_validate(source), tracking=True,
                        message="Already tracking this page. You'll be told when pricing changes.")
    check = _start_check(session, source.id)
    session.refresh(source)
    return TrackOut(source=SourceOut.model_validate(source), tracking=True,
                    message="Tracking started. We saved today's pricing as the baseline and will flag changes.",
                    check=check if isinstance(check, CheckOut) else None)


@app.get("/v1/research/sources/{source_id}/observations", response_model=list[ObservationOut],
         dependencies=admin)
def list_observations(source_id: uuid.UUID, limit: int = 20, session: Session = Depends(get_session)):
    _source_or_404(session, source_id)
    rows = session.execute(
        select(Observation).where(Observation.source_id == source_id)
        .order_by(Observation.captured_at.desc()).limit(min(limit, 100))
    ).scalars().all()
    out = []
    for obs in rows:
        fields = session.execute(
            select(ExtractedField).where(ExtractedField.observation_id == obs.id).order_by(ExtractedField.field_key)
        ).scalars().all()
        item = ObservationOut.model_validate(obs)
        item.fields = [FieldOut.model_validate(f) for f in fields]
        out.append(item)
    return out


@app.get("/v1/research/sources/{source_id}/events", response_model=list[EventOut], dependencies=admin)
def list_events(source_id: uuid.UUID, session: Session = Depends(get_session)):
    _source_or_404(session, source_id)
    return session.execute(
        select(ChangeEvent).where(ChangeEvent.source_id == source_id).order_by(ChangeEvent.first_seen_at.desc())
    ).scalars().all()


@app.get("/v1/admin/costs", response_model=list[CostRow], dependencies=admin)
def costs(session: Session = Depends(get_session)):
    rows = []
    for source in session.execute(select(PublicSource)).scalars():
        runs = session.execute(select(FetchRun).where(FetchRun.source_id == source.id)).scalars().all()
        if not runs:
            continue
        durations = sorted(r.duration_ms for r in runs if r.duration_ms)
        p95 = statistics.quantiles(durations, n=20)[18] if len(durations) >= 2 else (durations[0] if durations else None)
        rows.append(CostRow(
            source_id=source.id, canonical_url=source.canonical_url, runs=len(runs),
            http_requests=sum(r.http_requests for r in runs), bytes=sum(r.bytes for r in runs),
            duration_ms_p50=statistics.median(durations) if durations else None, duration_ms_p95=p95,
            estimated_cost_usd=str(sum(r.estimated_cost_usd for r in runs)),
        ))
    return rows


@app.get("/v1/admin/health", dependencies=admin)
def admin_health(session: Session = Depends(get_session)):
    counts = dict(session.execute(
        select(PublicSource.health_status, func.count()).group_by(PublicSource.health_status)
    ).all())
    policy = dict(session.execute(
        select(PublicSource.policy_status, func.count()).group_by(PublicSource.policy_status)
    ).all())
    return {"source_health": counts, "policy": policy}
