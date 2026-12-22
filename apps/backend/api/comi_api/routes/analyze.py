"""Paste-and-analyze: plans and highlights for a pricing link, a competitor
name or pasted pricing text, without creating a watch.

Any member may analyze. Link and name inputs fetch public pages under the
monitoring rules (address safety, robots.txt, a bounded request budget) and
are rate limited per organization and refused while billing has paused
checks (as discovery is); pasted text never fetches and is always allowed.
Tracking a result uses the competitor and watch endpoints, so
entitlements and quotas apply there."""

from __future__ import annotations

import hashlib
import uuid
from functools import partial

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from comi_contracts.analyze import AnalysisOut, AnalyzeIn
from comi_core import cache
from comi_core.models import utcnow
from comi_core.settings import get_settings
from comi_worker import billing
from comi_worker.analyze import analyze, classify_input
from comi_worker.render import render_remotely
from comi_worker.render_check import render_for_analysis
from comi_api import dispatch, ratelimit
from comi_api.deps import ALL_ROLES, OrgContext, get_session, require
from comi_api.errors import ApiError

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["analyze"])


@router.post("/analyze", response_model=AnalysisOut)
def analyze_input(org_id: uuid.UUID, body: AnalyzeIn, ctx: OrgContext = Depends(require(*ALL_ROLES)),
                  db: Session = Depends(get_session)):
    """Analyze one pasted or typed input. Results are not stored."""
    return run_analysis(db, ctx, body.input)


def run_analysis(db: Session, ctx: OrgContext, text: str) -> dict:
    """The analyze rules, shared with the assistant's analyze tool: link and
    name inputs are refused while billing pauses checks and are rate limited
    per organization; pasted text never fetches."""
    settings = get_settings()
    kind = classify_input(text)
    fetches = kind in ("url", "name")
    key = None
    if fetches:
        state = billing.org_billing_state(db, ctx.org_id, utcnow())
        if not state.checks_allowed:
            raise ApiError(409, "billing_paused", billing.REASON_TEXT.get(state.reason or "", "paused by billing"),
                           {"reason": state.reason})
        db.rollback()  # release the read before network work
        if settings.analyze_cache_ttl_s > 0:
            key = cache_key(text, kind)
            cached = cache.get_json(key)
            if cached is not None:
                return cached  # public page data; a hit costs no fetch and no rate-limit unit
        ratelimit.hit(settings.analyze_rate_per_org, "analyze", str(ctx.org_id))
    fetcher, _robots = dispatch.collectors()
    try:
        # robots=None: analyze() builds a robots policy that spends the same request budget.
        result = analyze(text, fetcher, renderer=_renderer(ctx.org_id)).to_dict()
    finally:
        fetcher.close()
    if key is not None and result.get("status") in CACHEABLE:
        cache.set_json(key, result, settings.analyze_cache_ttl_s)
    return result


# Someone is waiting for the answer, so don't queue long behind checks.
RENDER_QUEUE_WAIT_S = 8


def _renderer(org_id: uuid.UUID):
    """Opens JavaScript-only pages, charged to the plan's browser seconds."""
    settings = get_settings()
    if not settings.renderer_socket:
        return None
    return partial(render_for_analysis, org_id,
                   lambda initial: render_remotely(initial, settings, RENDER_QUEUE_WAIT_S))


# Outcomes worth reusing; transient failures and refusals are always re-checked.
CACHEABLE = {"complete", "partial", "choose"}


def cache_key(text: str, kind: str) -> str:
    normalized = " ".join(text.split()).rstrip("/")
    if kind == "name":
        normalized = normalized.lower()  # URL paths can be case-sensitive; names are not
    return "analyze:v1:" + hashlib.sha256(normalized.encode()).hexdigest()
