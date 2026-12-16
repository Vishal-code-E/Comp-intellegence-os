# R&D gate: research prototype (spec Section 02)

The first delivery is an instrumented research prototype. This folder holds
the inventory, policy decisions and trial results.

## Protocol

1. Fill `inventory.csv` (copy `inventory.example.csv`): start with 10 vendors,
   up to three URLs each (pricing, product, changelog).
2. For each URL, a person reviews the site's terms and sets
   `terms_reviewed=yes` only if collection is permitted. robots.txt is
   checked automatically but is **not** treated as permission (RFC 9309).
3. Run daily for 14 days (cron or Celery Beat):
   `python apps/backend/scripts/benchmark/run_trial.py docs/rd/inventory.csv benchmark-out/trial.csv`
4. Label extracted values by hand from stored evidence and add them to a
   labels file; measure with `apps/backend/scripts/benchmark/extraction_accuracy.py`.
5. Summarize: `python apps/backend/scripts/benchmark/summarize_trial.py benchmark-out/trial.csv`.
   Report live and fixture results separately.

## Gate metrics

| Metric | Minimum | Where measured |
|---|---|---|
| Accessibility | >= 85% of eligible pricing URLs | `summarize_trial.py` |
| Extraction | >= 95% field accuracy | `extraction_accuracy.py` with manual labels |
| Change quality | >= 95% precision, >= 90% recall | labeled events (fixtures: `apps/backend/tests/integration`) |
| Efficiency | < 30% browser-rendered; p50/p95 latency; cost | `summarize_trial.py`, `/v1/admin/costs` |
| Commercial | 15-20 interviews, 5 paid pilot commitments | outside this repo |

Fixture-only result today: 40/40 labeled fields correct (fictional pages).
No live benchmark has been run.
