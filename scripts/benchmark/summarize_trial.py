"""Summarize trial CSV output against the R&D gate metrics (Section 02).

Accessibility = approved URLs with a successful fetch / eligible URLs
(excluded and rejected URLs are reported separately). Latency p50/p95 and
estimated cost come from the resource measurements; browser share is 0
until browser rendering exists.
"""

from __future__ import annotations

import csv
import statistics
import sys
from collections import Counter
from decimal import Decimal


def pct(n: int, d: int) -> str:
    return f"{(100 * n / d):.1f}%" if d else "n/a"


def main(path: str) -> None:
    rows = list(csv.DictReader(open(path, newline="")))
    decisions = Counter(r["decision"] for r in rows)
    eligible = [r for r in rows if r["decision"] not in ("excluded", "rejected")]
    ok = [r for r in eligible if r["run_status"] in ("succeeded", "not_modified")]
    with_fields = [r for r in ok if r["fields"] not in ("", "0") or r["run_status"] == "not_modified"]
    durations = sorted(int(r["duration_ms"]) for r in rows if r["duration_ms"])
    cost = sum(Decimal(r["estimated_cost_usd"]) for r in rows if r["estimated_cost_usd"])
    browser = sum(1 for r in rows if r["browser_ms"] not in ("", "0"))
    print(f"rows: {len(rows)}  decisions: {dict(decisions)}")
    print(f"accessibility (eligible -> fetched): {pct(len(ok), len(eligible))}  [gate >= 85%]")
    print(f"extraction coverage (fetched -> fields): {pct(len(with_fields), len(ok))}")
    if durations:
        p95 = statistics.quantiles(durations, n=20)[18] if len(durations) > 1 else durations[0]
        print(f"latency p50={statistics.median(durations):.0f}ms p95={p95:.0f}ms")
    print(f"browser-rendered share: {pct(browser, len(ok))}  [target < 30%]")
    print(f"estimated resource cost: ${cost:.6f} (rate card is a placeholder)")
    print(f"events created/confirmed: {sum(int(r['events_created'] or 0) for r in rows)}/"
          f"{sum(int(r['events_confirmed'] or 0) for r in rows)}")


if __name__ == "__main__":
    main(sys.argv[1])
