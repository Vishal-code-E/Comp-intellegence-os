# Operations: running compeior outside a laptop

What the hardening work added and what a deployment must set. The full audit
behind it is in the project's "compeior production hardening audit" doc.

## Configuration guard

Set `COMI_ENV=production` on every deployed service. The API and Celery
refuse to start while any laptop-only setting is present (private hosts
allow-list, inline checks, `memory://` rate limits, missing secret key,
insecure cookies, localhost URLs, the `log` outbox sender, development
database credentials) and print the full list. Start from
`apps/backend/.env.production.example`.

## Client IPs behind proxies

Requests reach the API through the Vercel rewrite and the host's load
balancer, so the socket peer is the same for everyone. Set
`COMI_TRUSTED_PROXY_HOPS` to the number of proxies (usually 2). Without it,
every per-IP limit (sign-in, sign-up, SSO, contact form) is shared by all
users.

## Processes

| Service | Command | Instances |
|---|---|---|
| API | `uvicorn comi_api.main:app --workers 2` | 1+ |
| HTTP worker | `celery ... worker -Q http -c 4 --max-tasks-per-child 200` | 1+ |
| Scheduler worker | `celery ... worker -Q scheduler -c 2` | 1+ |
| Beat | `celery ... beat` | **exactly 1** |
| Migrations | `alembic upgrade head` | once per deploy, before the API |

## Health checks

- `GET /v1/health`: liveness (process up, database reachable). Use for the
  host's restart probe.
- `GET /v1/health/ready`: database, Redis, the scheduler and the page check
  worker. Returns 503 with the failing check. Point the uptime monitor here.
  What each check means is in [observability.md](observability.md).

## Limits and caching

- Per-host politeness: `COMI_HOST_FETCH_RATE` (default 30/minute) across
  scheduled checks, discovery and analyze, shared through Redis. Over the
  limit a request waits up to 10 s, then fails as transient and is retried.
- Analyze cache: link and name analyses that succeeded are reused for
  `COMI_ANALYZE_CACHE_TTL_S` (default 900 s) across organizations; a hit uses
  no fetch and no rate-limit unit. Blocked or failed results are not cached.
- Database: pool size, overflow, recycle and a 30 s statement timeout are
  configurable (`COMI_DB_*`).

## Outbox delivery

`COMI_OUTBOX_SENDER=none` keeps messages pending until a provider exists, so
nothing is lost. To add an email provider, implement `Sender.send(topic,
payload)` in `comi_worker/outbox.py` and select it in `get_sender`. The
`trial.ending`, `trial.ended` and `brief.weekly` payloads are finished emails
(`to`, `subject`, `text`, `html`); other topics still need a template. With
`log`, finished emails are printed in the worker log. Trial emails and weekly
briefs are only queued while a sender exists, so no stale backlog builds up;
if customers cannot pay yet, set `COMI_TRIAL_EXPIRY_ENABLED=false`. Failures
retry with exponential backoff (30 s doubling, max 6 h) and become `dead`
after `COMI_OUTBOX_MAX_ATTEMPTS`.

## Retention

`comi.prune_expired` runs daily and deletes expired sessions, old
idempotency keys, delivered outbox rows and finished discovery jobs
(`COMI_RETENTION_*`). Evidence, observations, audit logs, ledgers and billing
records are never pruned by it; it only clears the stored bodies of handled
payment webhooks after `COMI_RETENTION_BILLING_PAYLOAD_DAYS` (90), because
they contain billing names and emails.

## Logs, errors, metrics and alerts

See [observability.md](observability.md).
