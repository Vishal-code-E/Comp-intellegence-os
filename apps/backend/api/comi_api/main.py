"""FastAPI application (modular monolith API).

Tenant routes (Section 08) authenticate every request with a server-side
session cookie, resolve the organization from the caller's verified
membership and enforce roles and entitlements. Research/admin routes for
the R&D prototype remain behind the shared admin token.
"""

from __future__ import annotations

import uuid

from fastapi import Depends, FastAPI, Request, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from comi_api import errors, idempotency
from comi_api.deps import get_session
from comi_api import billing as billing_gateway
from comi_api.routes import (
    admin, analyze, assistant, auth, billing, competitors, events, orgs, research, subscription, support,
    watches, workspace,
)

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
    response: Response = await call_next(request)
    response.headers["x-request-id"] = rid
    return response


@app.get("/v1/health", tags=["health"])
def health(session: Session = Depends(get_session)) -> dict[str, str]:
    session.execute(text("select 1"))
    return {"status": "ok"}


# Fail at startup on a live Stripe key or a bad price map, not at the first payment.
billing_gateway.get_billing()

for module in (auth, orgs, subscription, billing, competitors, watches, events, workspace, analyze, assistant,
               support, admin, research):
    app.include_router(module.router)
