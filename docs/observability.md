# Observability: knowing when compeior is broken, and why

| Question | Where to look | Needs |
|---|---|---|
| Is it up? Are checks running? | `GET /v1/health/ready` | an uptime monitor |
| What failed, on which line? | Error tracker | `COMI_SENTRY_DSN` |
| What happened to this request? | JSON logs, by request ID | `COMI_LOG_JSON=true` |
| Is it slow, failing or falling behind? | `GET /metrics` and the dashboard | `COMI_METRICS_TOKEN` |

Everything is off or harmless until its setting is filled in, and none of it
is tied to one vendor.

## Uptime

Point an uptime monitor at `/v1/health/ready` and have it alert on anything
but 200. The body names what failed:

- `database`, `redis`: the API cannot reach them.
- `scheduler`: nothing has scheduled page checks for 3 minutes. Look at Beat,
  then `worker-scheduler`.
- `http_worker`: a small task that waits in the page check queue has not run
  for 15 minutes. The worker is down or the queue is stuck.

After the first deploy the last two are `stale` for about a minute. Use
`/v1/health` for the host's restart probe, not this one: restarting the API
does not fix a stopped worker.

## Logs

With `COMI_LOG_JSON=true` the API, workers and Beat write one JSON object per
line. Each API request has one line with `route`, `status`, `duration_ms` and
`org_id`; each background task has one with `task`, `state` and `duration_ms`.

`request_id` ties them together: it is on every line of the request and of the
tasks it queued, in the `x-request-id` header, and in the error message users
see. A scheduled task uses its own ID, passed on to the checks it queues.

Add searchable keys with `log.info("...", extra=logs.fields(watch_id=...))`.
Never log secrets, email addresses or page content.

## Errors

Set `COMI_SENTRY_DSN` to the address of a Sentry project or a compatible server
such as GlitchTip, on the API, both workers and Beat. Reported: unhandled
errors, failed tasks and `log.error` calls, tagged with the request ID and
service. `COMI_RELEASE` (for example the git commit) shows which deploy
started an error.

Not sent: request bodies, cookies, headers, query strings, IP addresses, task
arguments and local variables. With `COMI_ENV=production`, database errors
also leave out row values.

Errors in the browser are posted to `/v1/client-errors` and logged like the
rest, so the site needs no vendor script. Users see a page with a retry
button. Reports are limited to 5 per page load, 10 a minute per client and
300 an hour in total.

## Metrics and alerts

Set `COMI_METRICS_TOKEN` (32+ random characters in production) on every
service, and scrape `/metrics` on the API's own URL, not the site's, with
`Authorization: Bearer <token>`. Any Prometheus-compatible service works. Every
process adds its counts to Redis, so one scrape covers the whole deployment.

`infra/monitoring/alerts.yml` has the alert rules and
`infra/monitoring/grafana/dashboards/compeior.json` the dashboard; both can be
imported into a hosted service. To see them locally:

    docker compose --profile monitoring up

The dashboard is on http://localhost:3001 and alert states are on
http://localhost:9090/alerts. Locally nothing is sent; a deployment needs a
destination (email, Slack) in its monitoring service.

To add a metric, declare it in `core/comi_core/metrics.py` and call
`metrics.inc` or `metrics.observe`. Labels must have few possible values: use
route templates, never URLs, users or organization IDs.
