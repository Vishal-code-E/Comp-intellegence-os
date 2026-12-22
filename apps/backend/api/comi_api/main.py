"""FastAPI application (modular monolith API).

Tenant routes (Section 08) authenticate every request with a server-side
session cookie, resolve the organization from the caller's verified
membership and enforce roles and entitlements. Research/admin routes for
the R&D prototype remain behind the shared admin token.
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from comi_core import cache, error_tracking, heartbeat, logs, metrics
from comi_core.production import enforce
from comi_core.settings import get_settings
from comi_api import errors, idempotency
from comi_api.deps import get_session
from comi_api import billing as billing_gateway
from comi_api.routes import (
    account, admin, analyze, assistant, auth, billing, competitors, events, orgs, research, subscription, support,
    inbox, telemetry, watches, workspace,
)
from comi_api.routes import metrics as metrics_route

enforce(get_settings())
logs.configure(get_settings())
error_tracking.configure(get_settings(), "api")
metrics.start_background_flush()

log = logging.getLogger(__name__)

app = FastAPI(title="Comi API", version="0.2.0")
errors.install(app)
# Middleware added later wraps earlier ones: request IDs are assigned first.
idempotency.install(app)

METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}


@app.middleware("http")
async def request_id(request: Request, call_next):
    rid = request.headers.get("x-request-id")
    if not rid or len(rid) > 100 or not rid.isprintable():
        rid = uuid.uuid4().hex
    request.state.request_id = rid
    token = logs.request_id.set(rid)
    started = time.perf_counter()
    try:
        try:
            response: Response = await call_next(request)
        except Exception:  # noqa: BLE001 - last resort: log it and answer like every other error
            log.exception("unhandled error in %s %s", request.method, _route(request))
            response = JSONResponse(status_code=500, content=errors.error_body(
                request, "internal_error", "something went wrong on our side; quote the request ID to support"))
        _record(request, response.status_code, time.perf_counter() - started)
    finally:
        logs.request_id.reset(token)
    response.headers["x-request-id"] = rid
    # The API is reachable at its own URL, not only through the site's proxy.
    response.headers.setdefault("strict-transport-security", "max-age=31536000; includeSubDomains")
    response.headers.setdefault("x-content-type-options", "nosniff")
    response.headers.setdefault("x-frame-options", "DENY")
    response.headers.setdefault("referrer-policy", "no-referrer")
    response.headers.setdefault("cache-control", "no-store")
    return response


# Polled every few seconds by monitors: they would bury real requests in the log
# and make the share of failed requests look smaller than it is.
QUIET_ROUTES = {"/v1/health", "/v1/health/ready", "/metrics"}


def _route(request: Request) -> str:
    """The route template: real paths would put IDs in metric labels."""
    return getattr(request.scope.get("route"), "path", None) or "unmatched"


def _record(request: Request, status: int, seconds: float) -> None:
    route = _route(request)
    # Clients choose the method; anything unusual shares one label.
    method = request.method if request.method in METHODS else "OTHER"
    if route not in QUIET_ROUTES:
        metrics.inc("comi_http_requests", method=method, route=route, status=str(status))
        metrics.observe("comi_http_request_duration_seconds", seconds, method=method, route=route)
    elif status < 400:
        return
    # Not an error-level line: the cause was already logged, and errors go to the tracker.
    log.log(logging.WARNING if status >= 500 else logging.INFO, "%s %s %d", method, route, status, extra=logs.fields(
        method=method, route=route, status=status, duration_ms=round(seconds * 1000, 1),
        org_id=request.path_params.get("org_id")))


@app.get("/v1/health", tags=["health"])
def health(session: Session = Depends(get_session)) -> dict[str, str]:
    """Liveness: the process answers and reaches the database."""
    session.execute(text("select 1"))
    return {"status": "ok"}


@app.get("/v1/health/ready", tags=["health"])
def ready(session: Session = Depends(get_session)):
    """Readiness for uptime monitoring: database, Redis (queue, rate limits),
    the scheduler and the page check worker. 503 names what failed."""
    checks: dict[str, str] = {}
    try:
        session.execute(text("select 1"))
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001
        checks["database"] = "down"
    try:
        cache.backend().ping()
        checks["redis"] = "ok"
        for name in heartbeat.STALE_AFTER_S:
            checks[name] = "ok" if heartbeat.fresh(name) else "stale"
    except Exception:  # noqa: BLE001
        checks["redis"] = "down"
        checks.update({name: "unknown" for name in heartbeat.STALE_AFTER_S})
    healthy = all(v == "ok" for v in checks.values())
    return JSONResponse(status_code=200 if healthy else 503,
                        content={"status": "ok" if healthy else "degraded", "checks": checks})


# Fail at startup on a live Stripe key or a bad price map, not at the first payment.
billing_gateway.get_billing()

for module in (account, auth, orgs, subscription, billing, competitors, watches, events, workspace, analyze, assistant,
               support, inbox, telemetry, metrics_route, admin, research):
    app.include_router(module.router)
