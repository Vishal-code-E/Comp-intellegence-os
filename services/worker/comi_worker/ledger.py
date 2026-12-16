"""Resource ledger and cost allocation (Section 07).

Physical resources are recorded per fetch run with a versioned rate card.
Cost is split equally across the organizations served by the run; retry
overhead and rounding remainders stay visible as unallocated rows
(org_id NULL)."""

from __future__ import annotations

import uuid
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_core.models import CostAllocation, FetchRun, RateCard, ResourceLedger

Q = Decimal("0.00000001")


def _rates(session: Session, version: str) -> dict[str, Decimal]:
    rows = session.execute(select(RateCard).where(RateCard.version == version)).scalars()
    return {r.resource: Decimal(r.unit_cost_usd) for r in rows}


def record_resources(session: Session, run: FetchRun, rate_version: str) -> Decimal:
    rates = _rates(session, rate_version)
    usage = {
        "http_request": Decimal(run.http_requests),
        "bytes_in": Decimal(run.bytes),
        "compute_ms": Decimal(run.duration_ms),
        "browser_ms": Decimal(run.browser_ms),
    }
    total = Decimal(0)
    for resource, qty in usage.items():
        if qty == 0:
            continue
        cost = (qty * rates.get(resource, Decimal(0))).quantize(Q)
        total += cost
        session.execute(
            insert(ResourceLedger)
            .values(
                id=uuid.uuid4(), fetch_run_id=run.id, resource=resource, quantity=qty,
                rate_version=rate_version, estimated_cost_usd=cost,
                idempotency_key=f"{run.id}:{run.attempt}:{resource}",
            )
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
        )
    run.estimated_cost_usd = total
    return total


def allocate_costs(
    session: Session, run: FetchRun, org_ids: list[uuid.UUID], fetch_attempts: int = 1
) -> list[tuple[uuid.UUID | None, Decimal]]:
    """Equal-share rule ``equal_share_v1``. Idempotent per (run, org)."""
    total = Decimal(run.estimated_cost_usd or 0)
    attempts = max(1, fetch_attempts)
    overhead = (total * (attempts - 1) / attempts).quantize(Q)
    shareable = total - overhead
    orgs = sorted(set(org_ids))
    rows: list[tuple[uuid.UUID | None, Decimal]] = []
    if orgs:
        share = (shareable / len(orgs)).quantize(Q, rounding=ROUND_DOWN)
        rows = [(org, share) for org in orgs]
        overhead += shareable - share * len(orgs)
    else:
        overhead = total
    if overhead > 0:
        rows.append((None, overhead))
    for org, amount in rows:
        exists = session.execute(
            select(CostAllocation.id).where(
                CostAllocation.fetch_run_id == run.id,
                CostAllocation.org_id.is_(None) if org is None else CostAllocation.org_id == org,
            )
        ).first()
        if exists is None:
            session.add(CostAllocation(fetch_run_id=run.id, org_id=org, amount_usd=amount))
    return rows
