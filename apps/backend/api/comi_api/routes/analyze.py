"""Paste-and-analyze: plans and highlights for a pricing link, a competitor
name or pasted pricing text, without creating a watch.

Any member may analyze. Link and name inputs fetch public pages under the
monitoring rules (address safety, robots.txt, a bounded request budget) and
are rate limited per organization and refused while billing has paused
checks (as discovery is); pasted text never fetches and is always allowed.
Tracking a result uses the competitor and watch endpoints, so
entitlements and quotas apply there."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from comi_contracts.analyze import AnalysisOut, AnalyzeIn
from comi_core.models import utcnow
from comi_core.settings import get_settings
from comi_worker import billing
from comi_worker.analyze import analyze, classify_input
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
    if classify_input(text) in ("url", "name"):
        state = billing.org_billing_state(db, ctx.org_id, utcnow())
        if not state.checks_allowed:
            raise ApiError(409, "billing_paused", billing.REASON_TEXT.get(state.reason or "", "paused by billing"),
                           {"reason": state.reason})
        db.rollback()  # release the read before network work
        ratelimit.hit(get_settings().analyze_rate_per_org, "analyze", str(ctx.org_id))
    fetcher, _robots = dispatch.collectors()
    try:
        # robots=None: analyze() builds a robots policy that spends the same request budget.
        return analyze(text, fetcher).to_dict()
    finally:
        fetcher.close()
