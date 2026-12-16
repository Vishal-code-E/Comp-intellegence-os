import json
from pathlib import Path

import pytest

from comi_worker.diff import FieldSnapshot, canonical_hash, compare
from comi_worker.extract.pricing import extract_pricing
from comi_worker.normalize import parse_amount

SITES = Path(__file__).resolve().parents[1] / "fixtures" / "sites"


def snapshots(name):
    result = extract_pricing((SITES / name).read_bytes())
    return [FieldSnapshot(f.field_key, f.plan_key, f.normalized(), f.confidence, f.method) for f in result.fields], result


@pytest.mark.parametrize("raw,currency,minor", [
    ("29", "USD", 2900), ("1,299.50", "USD", 129950), ("1.299,50", "EUR", 129950),
    ("12,5", "EUR", 1250), ("1 290", "SEK", 129000), ("1290", "JPY", 1290), ("9.99", "GBP", 999),
])
def test_parse_amount(raw, currency, minor):
    assert parse_amount(raw, currency) == minor


def test_labeled_fixtures_extract_exactly():
    labels = json.loads((SITES / "labels.json").read_text())
    for name, expected in labels.items():
        if name.startswith("_"):
            continue
        result = extract_pricing((SITES / name).read_bytes())
        got = sorted(
            ({k: f.normalized()[k] for k in ("plan_key", "amount_minor", "currency", "billing_period", "pricing_unit")}
             for f in result.fields), key=lambda d: d["plan_key"])
        assert got == sorted(expected, key=lambda d: d["plan_key"]), name


def test_evidence_location_and_confidence_recorded():
    _, result = snapshots("acme/pricing.v1.html")
    team = next(f for f in result.fields if f.plan_key == "team")
    assert team.evidence_location.endswith("div.plan-card:nth-of-type(2)")
    assert 0 < team.confidence <= 1
    assert team.extras["trial_days"] == 14


def test_cosmetic_change_has_identical_hash():
    v2, _ = snapshots("acme/pricing.v2.html")
    v3, _ = snapshots("acme/pricing.v3.html")
    assert canonical_hash(v2) == canonical_hash(v3)
    assert compare(v2, v3, "complete") == []


def test_price_increase_detected():
    v1, _ = snapshots("acme/pricing.v1.html")
    v2, _ = snapshots("acme/pricing.v2.html")
    changes = compare(v1, v2, "complete")
    assert [(c.event_type, c.field_key) for c in changes] == [("price_increase", "pro|month|USD|-|flat")]
    assert changes[0].old_value["amount_minor"] == 2900 and changes[0].new_value["amount_minor"] == 3500


def test_plan_added_and_removed():
    v2, _ = snapshots("acme/pricing.v2.html")
    v4, _ = snapshots("acme/pricing.v4.html")
    kinds = {(c.event_type, c.field_key.split("|")[0]) for c in compare(v2, v4, "complete")}
    assert kinds == {("plan_added", "business"), ("plan_removed", "team")}


def test_missing_fields_are_not_removals_when_partial_or_empty():
    v2, _ = snapshots("acme/pricing.v2.html")
    v4, _ = snapshots("acme/pricing.v4.html")
    assert all(c.event_type != "plan_removed" for c in compare(v2, v4, "partial"))
    assert compare(v2, [], "empty") == []


def test_incompatible_billing_contexts_not_compared():
    monthly = FieldSnapshot("pro|month|USD|-|flat", "pro", {"amount_minor": 2900}, 0.9, "card_heuristic")
    yearly = FieldSnapshot("pro|year|USD|-|flat", "pro", {"amount_minor": 29000}, 0.9, "card_heuristic")
    changes = compare([monthly], [yearly], "complete")
    # yearly is new packaging; monthly is not reported as a price change or removal
    assert [(c.event_type, c.field_key) for c in changes] == [("packaging_change", "pro|year|USD|-|flat")]


def test_empty_page_extracts_nothing():
    _, result = snapshots("acme/pricing.empty.html")
    assert result.status == "empty"
