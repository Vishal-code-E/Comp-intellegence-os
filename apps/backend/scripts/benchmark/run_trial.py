"""R&D observation trial runner (spec Section 02 research protocol).

Reads a URL inventory CSV, registers each permitted URL (URL safety +
robots), runs one check per URL for today's slot and appends one metrics
row per URL to an output CSV. Run once a day for 14 days (cron), then
summarize with summarize_trial.py. No retrospective history is invented.

Only rows with terms_reviewed=yes are collected; others are recorded as
excluded so blocked/excluded URLs are reported separately.

Usage:
  python scripts/benchmark/run_trial.py docs/rd/inventory.csv benchmark-out/trial.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select

from comi_core.db import session_scope
from comi_core.models import ExtractedField, FetchRun
from comi_core.settings import get_settings
from comi_worker.evidence import LocalEvidenceStore
from comi_worker.fetch import SafeFetcher
from comi_worker.pipeline import register_source, run_check
from comi_worker.robots import RobotsPolicy
from comi_worker.safety import UnsafeURLError

COLUMNS = [
    "date", "vendor", "category", "url_type", "url", "decision", "reason", "run_status", "http_status",
    "bytes", "duration_ms", "http_requests", "fetch_attempts", "browser_ms", "fields", "observation_status",
    "events_created", "events_confirmed", "estimated_cost_usd",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("inventory")
    ap.add_argument("output")
    ap.add_argument("--slot", default=datetime.now(timezone.utc).strftime("trial-%Y%m%d"))
    args = ap.parse_args()

    settings = get_settings()
    fetcher = SafeFetcher(settings)
    robots = RobotsPolicy(fetcher)
    evidence = LocalEvidenceStore(settings.evidence_dir)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    new_file = not out.exists()
    today = datetime.now(timezone.utc).date().isoformat()

    with open(args.inventory, newline="") as f_in, open(out, "a", newline="") as f_out:
        writer = csv.DictWriter(f_out, fieldnames=COLUMNS)
        if new_file:
            writer.writeheader()
        for row in csv.DictReader(f_in):
            rec = {k: "" for k in COLUMNS}
            rec.update(date=today, vendor=row["vendor"], category=row.get("category", ""),
                       url_type=row.get("url_type", ""), url=row["url"])
            if row.get("terms_reviewed", "").strip().lower() != "yes":
                rec.update(decision="excluded", reason="terms not reviewed")
                writer.writerow(rec)
                continue
            try:
                with session_scope() as session:
                    source = register_source(session, row["url"], robots)
                    source_id, policy, reason = source.id, source.policy_status, source.policy_reason
            except UnsafeURLError as exc:
                rec.update(decision="rejected", reason=exc.reason)
                writer.writerow(rec)
                continue
            rec.update(decision=policy, reason=reason or "")
            if policy != "approved":
                writer.writerow(rec)
                continue
            with session_scope() as session:
                o = run_check(session, source_id, args.slot, fetcher, robots, evidence)
                run = session.get(FetchRun, o.run_id)
                fields = 0
                if o.observation_id:
                    fields = session.execute(select(func.count()).select_from(ExtractedField).where(
                        ExtractedField.observation_id == o.observation_id)).scalar_one()
                rec.update(
                    run_status=o.status, http_status=run.http_status or "", bytes=run.bytes,
                    duration_ms=run.duration_ms, http_requests=run.http_requests,
                    fetch_attempts=o.fetch_attempts, browser_ms=run.browser_ms, fields=fields,
                    observation_status=o.note or ("observed" if o.observation_id else ""),
                    events_created=len(o.events_created), events_confirmed=len(o.events_confirmed),
                    estimated_cost_usd=str(run.estimated_cost_usd),
                )
            writer.writerow(rec)
            f_out.flush()
    fetcher.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
