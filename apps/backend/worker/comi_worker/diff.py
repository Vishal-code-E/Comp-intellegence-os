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
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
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


# ------------------------------------------------ product and changelog pages

# More changes than this at once is a redesign, reported as one event.
MAX_SECTION_CHANGES = 8
SIMILAR_TITLE = 0.8


def compare_releases(baseline: list[FieldSnapshot], current: list[FieldSnapshot],
                     current_status: str) -> list[Change]:
    """New changelog entries. Entries leaving the page (pagination) are never
    a change, an older entry that slides into view is not a release, and an
    entry whose title was corrected is still the same release."""
    old = {f.field_key for f in baseline}
    old_dates = [d for f in baseline if (d := f.normalized.get("date"))]
    gone = [f.normalized for f in baseline if f.field_key not in {c.field_key for c in current}]
    changes = []
    for f in sorted(current, key=lambda f: f.field_key):
        if f.field_key in old:
            continue
        date, title = f.normalized.get("date"), str(f.normalized.get("title") or "")
        if date and old_dates and date < min(old_dates):
            continue
        if any(g.get("date") == date and SequenceMatcher(None, str(g.get("title") or ""), title).ratio()
               >= SIMILAR_TITLE and _numbers(g.get("title")) == _numbers(title) for g in gone):
            continue
        changes.append(Change("release", f.field_key, None, f.normalized, f.confidence))
    return changes


def _numbers(title: Any) -> list[str]:
    """Versions distinguish otherwise similar titles ("v2.3" and "v2.4")."""
    return re.findall(r"\d+", str(title or ""))


def compare_sections(baseline: list[FieldSnapshot], current: list[FieldSnapshot],
                     current_status: str) -> list[Change]:
    """Product page sections added, removed or reworded."""
    if current_status == "empty":
        return []
    old = {f.field_key: f for f in baseline}
    new = {f.field_key: f for f in current}
    added, removed = sorted(new.keys() - old.keys()), sorted(old.keys() - new.keys())
    if current_status != "complete":
        removed = []
    changes = [
        Change("feature_change", k, old[k].normalized, new[k].normalized, min(old[k].confidence, new[k].confidence))
        for k in sorted(old.keys() & new.keys()) if old[k].normalized != new[k].normalized
    ]
    changes += [Change("feature_change", k, None, new[k].normalized, new[k].confidence) for k in added]
    changes += [Change("feature_change", k, old[k].normalized, None, old[k].confidence) for k in removed]
    if len(changes) <= MAX_SECTION_CHANGES:
        return changes

    def titles(source: dict[str, FieldSnapshot], keys: list[str]) -> list[str]:
        return [str(source[k].normalized.get("title")) for k in keys[:10]]

    return [Change(
        "feature_change", "page", {"kind": "page", "sections": len(old), "removed": titles(old, removed)},
        {"kind": "page", "sections": len(new), "added": titles(new, added), "changes": len(changes)},
        min(c.confidence for c in changes),
    )]
