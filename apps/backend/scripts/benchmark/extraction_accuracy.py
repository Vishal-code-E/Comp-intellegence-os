"""Field-level extraction accuracy against manual labels (gate: >= 95%).

Labels file format: {"relative/page.html": [{"plan_key", "amount_minor",
"currency", "billing_period", "pricing_unit"}, ...]}. Each labeled field
counts once per attribute; extra extracted plans count as errors.

Usage: python scripts/benchmark/extraction_accuracy.py tests/fixtures/sites/labels.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from comi_worker.extract.pricing import extract_pricing

ATTRS = ("amount_minor", "currency", "billing_period", "pricing_unit")


def main(labels_path: str) -> None:
    labels_file = Path(labels_path)
    labels = json.loads(labels_file.read_text())
    total = correct = extra = 0
    for page, expected in labels.items():
        if page.startswith("_"):
            continue
        result = extract_pricing((labels_file.parent / page).read_bytes())
        got = {f.plan_key: f.normalized() for f in result.fields}
        for exp in expected:
            actual = got.pop(exp["plan_key"], None)
            for attr in ATTRS:
                total += 1
                if actual is not None and actual.get(attr) == exp[attr]:
                    correct += 1
                else:
                    print(f"  miss {page} {exp['plan_key']}.{attr}: expected {exp[attr]!r}, "
                          f"got {None if actual is None else actual.get(attr)!r}")
        extra += len(got)
        for plan in got:
            print(f"  extra plan {page} {plan}")
    accuracy = correct / total if total else 0
    print(f"field accuracy: {correct}/{total} = {accuracy:.1%}  extra plans: {extra}  [gate >= 95%]")


if __name__ == "__main__":
    main(sys.argv[1])
