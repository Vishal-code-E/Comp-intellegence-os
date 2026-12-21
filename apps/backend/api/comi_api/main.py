"""FastAPI application (modular monolith API).

Tenant routes (Section 08) authenticate every request with a server-side
session cookie, resolve the organization from the caller's verified
membership and enforce roles and entitlements. Research/admin routes for
the R&D prototype remain behind the shared admin token.
"""

from __future__ import annotations

import time
import uuid

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from comi_core import cache, logs
from comi_core.production import enforce
from comi_core.settings import get_settings
from comi_api import errors, idempotency
from comi_api.deps import get_session
from comi_api import billing as billing_gateway
from comi_api.routes import (
    admin, analyze, assistant, auth, billing, competitors, events, orgs, research, subscription, support,
    watches, workspace,
)

enforce(get_settings())
logs.configure(get_settings())

app = FastAPI(title="Comi API", version="0.2.0")
errors.install(app)
# Middleware added later wraps earlier ones: request IDs are assigned first.
idempotency.install(app)


@app.middleware("http")
async def request_id(request: Request, call_next):
    rid = request.headers.get("x-request-id")
    if not rid or len(rid) > 100 or not rid.isprintable():
        rid = uuid.uuid4().hex
    request.state.request_id = rid
    token = logs.request_id.set(rid)
    try:
        response: Response = await call_next(request)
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


@app.get("/v1/health", tags=["health"])
def health(session: Session = Depends(get_session)) -> dict[str, str]:
    """Liveness: the process answers and reaches the database."""
    session.execute(text("select 1"))
    return {"status": "ok"}


SCHEDULER_STALE_S = 180  # Beat ticks every 60 s


@app.get("/v1/health/ready", tags=["health"])
def ready(session: Session = Depends(get_session)):
    """Readiness for uptime monitoring: database, Redis (queue, rate limits)
    and a recent scheduler heartbeat. 503 names what failed."""
    checks: dict[str, str] = {}
    try:
        session.execute(text("select 1"))
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001
        checks["database"] = "down"
    try:
        r = cache.backend()
        r.ping()
        checks["redis"] = "ok"
        beat = r.get("comi:heartbeat:scheduler")
        age = time.time() - float(beat) if beat else None
        checks["scheduler"] = "ok" if age is not None and age < SCHEDULER_STALE_S else "stale"
    except Exception:  # noqa: BLE001
        checks["redis"] = "down"
        checks["scheduler"] = "unknown"
    healthy = all(v == "ok" for v in checks.values())
    return JSONResponse(status_code=200 if healthy else 503,
                        content={"status": "ok" if healthy else "degraded", "checks": checks})


# Fail at startup on a live Stripe key or a bad price map, not at the first payment.
billing_gateway.get_billing()

for module in (auth, orgs, subscription, billing, competitors, watches, events, workspace, analyze, assistant,
               support, admin, research):
    app.include_router(module.router)
