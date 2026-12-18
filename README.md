# Comi: competitor intelligence research prototype

Phase 1 of the Competitor Intelligence SaaS spec (v0.1): an instrumented
research prototype for the R&D gate. Deterministic collection, extraction
and change detection; no mandatory LLM calls; no CAPTCHA or robots bypass.

## Layout

```
apps/web/              Next.js placeholder (research source list)
services/api/          FastAPI: health + research/admin routes
services/worker/       collection, extraction, events, scheduler, Celery
packages/core/         settings, DB session, SQLAlchemy data model
packages/contracts/    API contracts (pydantic) + exported JSON Schema
migrations/            Alembic migrations (append-only triggers, seed plans/rate card)
tests/fixtures/        fictional fixture pages, robots.txt, manual labels
tests/unit, tests/integration
infra/                 Dockerfile
docs/rd/               R&D protocol, inventory template
docs/decisions.md      decisions taken and open questions
scripts/benchmark/     trial runner, summary, extraction accuracy
```

## Paste and analyze (main screen)

The web app opens on one box. The user pastes a pricing page link, types a
competitor's name, or pastes the pricing text (or page HTML). `POST /v1/analyze`
returns the plans plus plain-language highlights (free plan, cheapest paid
plan, per-user pricing, sales-led tier, trial). From the result, "Track price
changes" calls `POST /v1/analyze/track`, which registers the page as a source
and saves the first observation as the baseline. Names are resolved by trying
`<name>.com/.io/.ai/.co/pricing`; links to a bare domain try `/pricing`,
`/plans`, then `/`. All fetching goes through the same SSRF, robots and
bounded-fetch rules as monitoring.

Run it: start the API and fixtures as below, then in `apps/web` run
`COMI_ADMIN_TOKEN=<token> npm run dev` and open http://localhost:3000.
Try `http://127.0.0.1:8900/acme/pricing` with `COMI_ALLOW_PRIVATE_HOSTS=127.0.0.1`.

## What works

| Spec item | Where |
|---|---|
| MON-01 URL validation, SSRF controls, robots.txt, source registry | `safety.py`, `robots.py`, `pipeline.register_source` |
| MON-03 HTTP fetch: timeouts, conditional GET, bounded bytes/redirects, retries with jitter | `fetch.py` |
| MON-04/05 pricing extraction (JSON-LD + card heuristics), normalization, evidence location, confidence | `extract/pricing.py`, `normalize.py` |
| MON-06 immutable observations, normalized hash, content-addressed evidence | `pipeline._observe`, `evidence.py`, DB triggers |
| MON-07 diff, classification, confirmation over consecutive checks | `diff.py`, `pipeline._evaluate` |
| MON-08 once-per-watch delivery via outbox; failures are health status | `pipeline._deliver` |
| Shared fetch per source/slot, leases, quota reservation, usage ledger | `scheduler.py`, `quota.py` |
| Resource ledger, versioned rate card, equal-share cost allocation | `ledger.py` |

## Develop in VS Code

```
git clone https://github.com/Vishal-code-E/comp-intellegence-os.git && cd comp-intellegence-os
code .
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"   # Windows: .venv\Scripts\pip
cp .env.example .env
docker compose up -d postgres redis
docker compose exec postgres createdb -U comi comi_test
docker compose run --rm migrate
COMI_DATABASE_URL=postgresql+psycopg://comi:comi@localhost:5432/comi_test .venv/bin/pytest
```

In VS Code, pick `.venv` as the Python interpreter (Command Palette, "Python: Select
Interpreter"). The Python and Docker extensions are recommended. Start
the full stack with `docker compose up api worker beat fixtures`; the API
runs on http://localhost:8000/docs.

## Run locally (Docker)

```
cp .env.example .env
docker compose up -d postgres redis
docker compose run --rm migrate
docker compose up api worker beat fixtures
```

Set `COMI_ADMIN_TOKEN` in `.env` to use the research routes, e.g.

```
curl -X POST localhost:8000/v1/research/sources -H "x-admin-token: $TOKEN" \
  -H 'content-type: application/json' -d '{"url": "https://vendor.example/pricing"}'
curl -X POST localhost:8000/v1/research/sources/<id>/checks -H "x-admin-token: $TOKEN"
```

## Run tests (no Docker)

Needs PostgreSQL 16 reachable at `COMI_DATABASE_URL` (a `comi_test` database).

```
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
COMI_DATABASE_URL=postgresql+psycopg://comi@localhost:5432/comi_test .venv/bin/pytest
.venv/bin/python scripts/benchmark/extraction_accuracy.py tests/fixtures/sites/labels.json
```

Tests start the fixture server on 127.0.0.1 and allow-list only that host.
