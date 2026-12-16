"""Quota alerts at 70%, 90% and 100% (Section 07 "Operational safeguards").

Evaluated inside the reservation transaction (under the org row lock), so
a threshold is recorded exactly once per (org, cycle, metric, threshold)
by a unique constraint, and its outbox message commits atomically with it.
"""

from __future__ import annotations

import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_core.models import Outbox, UsageAlert
from comi_core.settings import get_settings


def crossed(used: int, limit: int, thresholds: list[int]) -> list[int]:
    if limit <= 0:
        return []
    return [t for t in thresholds if used * 100 >= t * limit]


def evaluate(session: Session, org_id: uuid.UUID, period: str, used: int, limit: int | None,
             metric: str = "checks_per_cycle") -> list[int]:
    """Record and enqueue every newly crossed threshold. Returns the
    thresholds fired by this call (already-fired ones are skipped)."""
    if not limit:
        return []
    fired = []
    for threshold in crossed(used, limit, get_settings().alert_thresholds):
        alert_id = session.execute(
            insert(UsageAlert)
            .values(id=uuid.uuid4(), org_id=org_id, period=period, metric=metric, threshold_pct=threshold,
                    used=used, limit_value=limit)
            .on_conflict_do_nothing(constraint="uq_usage_alerts_once")
            .returning(UsageAlert.id)
        ).scalar_one_or_none()
        if alert_id is None:
            continue
        fired.append(threshold)
        session.execute(
            insert(Outbox)
            .values(id=uuid.uuid4(), topic="usage.alert",
                    dedup_key=f"usage-alert:{org_id}:{period}:{metric}:{threshold}",
                    payload={"org_id": str(org_id), "period": period, "metric": metric,
                             "threshold_pct": threshold, "used": used, "limit": limit,
                             "alert_id": str(alert_id)})
            .on_conflict_do_nothing(index_elements=["dedup_key"])
        )
    return fired
