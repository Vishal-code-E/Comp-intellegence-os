"""Change classification between a verified baseline and a new observation
(MON-06 / MON-07). Pure functions, no I/O.

Rules
* Fields are compared only within the same compatible context: plan,
  billing period, currency, region and pricing unit form the field key, so a
  monthly price is never compared with an annual one.
* Identical normalized values produce no event.
* A missing field is not a removal. ``plan_removed`` is only emitted when
  the new observation is complete, used the same extraction method and the
  plan is absent entirely; such events still go through confirmation.
* Partial or empty observations produce no removals (health issue instead).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FieldSnapshot:
    field_key: str
    plan_key: str
    normalized: dict[str, Any]
    confidence: float
    method: str


@dataclass(frozen=True)
class Change:
    event_type: str
    field_key: str
    old_value: dict[str, Any] | None
    new_value: dict[str, Any] | None
    confidence: float


def canonical_hash(fields: list[FieldSnapshot]) -> str:
    """Stable hash of the normalized commercial content of an observation."""
    payload = sorted(
        ({"k": f.field_key, "v": f.normalized} for f in fields), key=lambda x: x["k"]
    )
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _classify_value_change(old: dict[str, Any], new: dict[str, Any]) -> str:
    o_amt, n_amt = old.get("amount_minor"), new.get("amount_minor")
    if o_amt is not None and n_amt is not None and o_amt != n_amt:
        return "price_increase" if n_amt > o_amt else "price_decrease"
    if old.get("price_kind") != new.get("price_kind") or (o_amt is None) != (n_amt is None):
        return "packaging_change"
    if old.get("trial_days") != new.get("trial_days"):
        return "trial_change"
    return "packaging_change"


def compare(
    baseline: list[FieldSnapshot],
    current: list[FieldSnapshot],
    current_status: str,
) -> list[Change]:
    if current_status == "empty":
        return []
    old = {f.field_key: f for f in baseline}
    new = {f.field_key: f for f in current}
    old_plans = {f.plan_key for f in baseline}
    new_plans = {f.plan_key for f in current}
    old_methods = {f.method for f in baseline}
    new_methods = {f.method for f in current}
    changes: list[Change] = []

    for key in sorted(old.keys() & new.keys()):
        o, n = old[key], new[key]
        if o.normalized == n.normalized:
            continue
        changes.append(
            Change(_classify_value_change(o.normalized, n.normalized), key, o.normalized,
                   n.normalized, min(o.confidence, n.confidence))
        )

    for key in sorted(new.keys() - old.keys()):
        n = new[key]
        kind = "plan_added" if n.plan_key not in old_plans else "packaging_change"
        changes.append(Change(kind, key, None, n.normalized, n.confidence * 0.95))

    removals_allowed = current_status == "complete" and old_methods == new_methods
    for key in sorted(old.keys() - new.keys()):
        o = old[key]
        if o.plan_key in new_plans:
            # Plan still present under another context (e.g. new currency or
            # period). The added key is reported; the missing one is unknown.
            continue
        if removals_allowed:
            changes.append(Change("plan_removed", key, o.normalized, None, o.confidence * 0.8))
    return changes
