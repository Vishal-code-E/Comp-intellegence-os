# Operations: running compeior outside a laptop

What the hardening work added and what a deployment must set. The full audit
behind it is in the project's "compeior production hardening audit" doc.

## Configuration guard

Set `COMI_ENV=production` on every deployed service. The API and Celery
refuse to start while any laptop-only setting is present (private hosts
allow-list, inline checks, `memory://` rate limits, missing secret key,
insecure cookies, localhost URLs, the `log` outbox sender, incomplete email settings, development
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

## Email

Every email and alert is an outbox row, written with the change that caused it.
`comi.relay_outbox` sends what is due every 30 seconds.

To connect a provider:

1. Verify your sending domain with it and add the SPF and DKIM records it gives
   you (and a DMARC record), or mail lands in spam.
2. Set `COMI_EMAIL_FROM`, `COMI_TEAM_EMAIL` and one of:
   - `COMI_OUTBOX_SENDER=smtp` with `COMI_SMTP_HOST`, `_PORT`, `_USERNAME`,
     `_PASSWORD`: works with any provider. Port 587 uses `starttls`, port 465 `tls`.
   - `COMI_OUTBOX_SENDER=resend` with `COMI_RESEND_API_KEY`: over HTTPS, for
     hosts that block SMTP (Railway below its Pro plan).
3. From `apps/backend`, with those settings:
   `python scripts/send_test_email.py you@example.com`
4. Restart the API, both workers and Beat.

| Goes to | What |
|---|---|
| The person | verification, invitation, password reset and change, account deleted |
| Owners | trial ending and ended |
| Owners and admins | usage alerts, failed and recovered payments, plan changes, cancellation (also in the app) |
| Members who want it | weekly brief |
| `COMI_TEAM_EMAIL` | contact form (reply answers the sender), cost alerts, chargebacks, duplicate subscriptions |

Without a provider (`none`), account emails and messages for the team wait and
are sent once one is connected; by then old links may have expired. Trial
notices, usage and billing emails and briefs are not queued at all, so no stale
backlog goes out. If customers cannot pay yet, set
`COMI_TRIAL_EXPIRY_ENABLED=false`.

Failures retry with exponential backoff (30 s doubling, max 6 h) and become
`dead` after `COMI_OUTBOX_MAX_ATTEMPTS` (8, about an hour), which raises an
alert. After three failures in a row the relay stops until its next run.
A crash can repeat one message; Resend drops the repeat.

## Retention

`comi.prune_expired` runs daily and deletes expired sessions, old
idempotency keys, delivered outbox rows, finished discovery jobs and read
notifications
(`COMI_RETENTION_*`). Evidence, observations, audit logs, ledgers and billing
records are never pruned by it; it only clears the stored bodies of handled
payment webhooks after `COMI_RETENTION_BILLING_PAYLOAD_DAYS` (90), because
they contain billing names and emails.

## Logs, errors, metrics and alerts

See [observability.md](observability.md).
