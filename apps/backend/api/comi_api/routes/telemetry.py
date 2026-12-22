"""Errors from the browser. They are logged like server errors, so they reach
the same log search and error tracker without a second vendor script."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request, Response

from comi_contracts.telemetry import ClientErrorIn
from comi_core import logs, metrics
from comi_core.settings import get_settings
from comi_api import ratelimit

log = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["telemetry"])


@router.post("/client-errors", status_code=204)
def client_error(body: ClientErrorIn, request: Request) -> Response:
    """Record an error from the web app (public; limited per client and in total)."""
    s = get_settings()
    ratelimit.hit(s.client_error_rate_per_ip, "client-error:ip", ratelimit.client_ip(request))
    ratelimit.hit(s.client_error_rate_total, "client-error:total")
    metrics.inc("comi_client_errors", kind=body.kind)
    log.error("browser: %s", " ".join(body.message.split()), extra=logs.fields(
        source="browser", kind=body.kind, page=body.path.split("?")[0].split("#")[0], stack=body.stack,
        digest=body.digest))
    return Response(status_code=204)
