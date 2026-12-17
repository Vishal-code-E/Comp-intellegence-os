# Implementation decisions and open questions (Phase 1)

Decisions taken while implementing spec v0.1. Items marked **OPEN** need a
founder/engineering decision.

## Collection policy
- **OPEN, robots 401/403:** RFC 9309 treats 4xx robots responses as
  "unavailable" (crawl allowed). We treat 401/403 as explicit blocking and
  stop, because the spec says to stop on explicit blocking. Other 4xx allow;
  5xx/unreachable disallow (per RFC).
- Only default ports (80/443) are accepted for user URLs. Fixture hosts are
  allow-listed by `COMI_ALLOW_PRIVATE_HOSTS` (must be empty in production).
- DNS rebinding is prevented by connecting to the vetted IP with Host/SNI set
  to the real hostname. Ambient proxy env vars are ignored (`trust_env=False`);
  an egress proxy option is not implemented yet.
- HTTP 401/403/451 and CAPTCHA/challenge pages stop the source (policy
  `blocked`), with no retry. Redirects to internal addresses mark the source
  `unsupported`.
- Circuit breaker is per source (3 failures, then 1h doubling to 24h). The
  spec says per domain; per-domain rate caps are not built yet.

## Change detection
- **OPEN, confirmation:** every change (price, plan added/removed) requires
  `COMI_CONFIRMATIONS_REQUIRED=2` consecutive identical observations before
  it is confirmed and delivered. On a 24h Starter watch this delays alerts
  by one interval. Alternative: confirm immediately for high-confidence
  JSON-LD price changes and only require a second check for removals.
- Field key = plan + billing period + currency + region + unit, so
  incompatible contexts are never compared.
- `plan_removed` is only emitted when the observation is complete, uses the
  same extraction method, and the plan is absent entirely.
- Free and "contact sales" plans use billing period `none`.
- Parser version change: no diff across versions; the new observation
  becomes the baseline and an audit log entry records the drift.

## Quotas and costs
- An empty extraction (page fetched, nothing found) releases the quota
  reservation, treating it as a service-side failure. 304 consumes a unit.
- Watches due in the same UTC hour share one physical fetch (slot key).
  A watch that joins a slot already fetched is served by that run but does
  not share its cost (cost is allocated once, to orgs served at fetch time).
- Retry overhead and rounding remainders are recorded as unallocated cost
  rows (`org_id` NULL).
- Rate card `2026-12-draft` values are placeholders, not provider quotes.
- An org without a `checks_per_cycle` entitlement cannot schedule checks.

## Auth and tenancy (DEV-01)
- Server-side sessions (hashed random token in an HttpOnly cookie) plus a
  synchronizer CSRF token, rather than JWT access tokens, so logout and
  revocation are immediate.
- OIDC via Authlib (`OAuth2Client` on httpx2, PKCE S256) and joserfc for ID
  token verification; the deprecated `authlib.jose` is not used.
- Seat reservation, page/competitor limits and quota reservation serialize
  on the organization row lock (same lock as `comi_worker.quota.reserve`).
- Manual checks are named after the idempotency record (or a random ID),
  so a retry after a 5xx can reserve again while a replay cannot.
- See README "Spec ambiguities and the choices made" for the open product
  questions (Analyst grant, default plan, unverified SSO emails, etc.).

## Plans, entitlements and usage (Step 2)
- Plan and add-on economics live in `comi_worker` (`plans`, `projection`,
  `alerts`, `guardrails`, `lifecycle`) next to `quota` and `ledger`, so the
  API, the scheduler and the Celery jobs share one implementation;
  `comi_api.entitlements` only maps it to HTTP errors.
- Plan versions are independent of provider price IDs (`provider_prices`
  maps provider IDs to a plan or add-on version). Entitlement rows are
  end-dated, never edited, so past limits stay auditable.
- Projection enforcement uses max(current cycle, next cycle) so a schedule
  accepted today does not run out of quota at the next renewal.
- Usage alerts are evaluated inside `quota.reserve` under the org lock, with a
  unique row per (org, cycle, metric, threshold) and an outbox message in the
  same transaction, so concurrent reservations alert exactly once.
- Downgrades are `plan_changes` rows (one scheduled per org) applied by the
  renewal job with `FOR UPDATE SKIP LOCKED`. The result (kept, paused,
  slowed, suspended, revoked) is stored on the row and sent to the outbox.
- Suspended members are a membership status, not a deletion. `org_context`
  gives them Viewer-level read access until `subscriptions.grace_until`.
- Billing is a `BillingGateway` protocol with a not-configured default.

## Page discovery (MON-02)
- `POST /v1/orgs/{id}/competitors/{cid}/discover` (Owner, Admin) creates a
  `discovery_jobs` row and returns 202 with its ID; `GET …/discover[?job_id=]`
  returns status and ranked candidates. Jobs, results and costs are scoped
  to the organization; another org gets 404 even for the same website.
- Suggestions never create watches. Approval is the ordinary
  `POST /v1/orgs/{id}/watches`, so URL safety, robots, the active-page
  limit and the check projection apply unchanged.
- Sources, in rank weight order: navigation links (50), RSS/Atom feeds and
  sitemaps, including robots.txt `Sitemap:` entries and one level of
  sitemap index (35), other homepage links (30), common paths `/pricing`,
  `/plans`, `/changelog`, `/releases` (20). A candidate is kept only if it
  answers 200 with HTML on the competitor's host (or its `www.` twin), and
  gets +20 when its title or h1 names the page type. Each candidate carries
  its reasons.
- Bounds per job: 28 HTTP requests (robots, redirects and retries
  included), 12 pages, 6 XML documents, 2,000 links, 60 s wall clock,
  then the Celery soft limit (90 s). Every request goes through the
  pinned `SafeFetcher` (SSRF checks per hop); every redirect is re-checked
  for scope and robots. XML is parsed without entity expansion or network.
- Cost: one `fetch_runs` row per job (slot `discovery:{job}`) on a
  tenant-neutral inventory source, recorded in the resource ledger and
  allocated to the requesting org only.
- Abuse limits: a queued job is reused; new crawls are rate limited per org
  (`COMI_DISCOVERY_RATE_PER_ORG`, 10/hour). A job queued for 10 minutes is
  treated as lost (`discovery_lost`) so it cannot block new requests. With
  `COMI_INLINE_CHECKS` the job runs in-process (no broker needed locally).
- Only pricing pages are extracted today; product and changelog suggestions
  are informational until those extractors exist.

## Browser rendering
- A check renders only when the plain HTML is a JavaScript shell (scripts
  plus an empty app root or a "requires JavaScript" noscript) and the
  pricing extractor finds nothing. The rendered HTML then goes through the
  same extraction, observation, diff and confirmation path as plain HTML.
- Isolation: Chromium runs in a separate `renderer` container with no
  network (`network_mode: none`), read-only root, all capabilities dropped,
  `no-new-privileges`, a seccomp profile (`infra/chromium-seccomp.json`,
  Chromium's own sandbox stays on), 768 MB memory, 160 pids. Every request
  the page makes crosses a Unix socket to the HTTP worker, which applies
  URL safety, DNS pinning and robots to each one. The private-host fixture
  allowlist is always off for browser work. Downloads, service workers,
  WebSockets, non-GET requests, subframes and images/fonts/media are refused.
- Limits per render: 12 s from the renderer accepting the job, 24
  forwarded subrequests, 8 MB transferred, 3 MB HTML. A robots-disallowed
  subrequest is skipped; an unsafe destination or a bot challenge fails the
  render (`render_blocked`), never retried around.
- The renderer handles one page at a time. Waiting for it (up to 30 s) is
  `render_unavailable` and not charged; the clock and the charge start at
  its `accepted` reply. A watchdog exits the renderer 5 s past the deadline
  and the container runtime (`init: true`) reaps Chromium and restarts it.
- Budget: browser seconds are a separate plan metric. Before rendering, each
  org served by the shared check reserves the 12 s maximum under a per-org
  advisory lock (reservations count against the allowance, so concurrent
  renders cannot overspend). After the render the reservation is committed
  at the measured seconds, or released if nothing ran. Orgs without
  allowance are excluded from that check (no delivery, their logical check
  is released) while the others still get it.
- Each physical render is its own `fetch_runs` row (slot `render:…`,
  linked from the check by `render_run_id`) with its own resource ledger
  entry and cost allocation to the orgs whose budget paid for it. A render
  lease lost with its worker is charged at the reserved maximum after five
  minutes (`reconcile_renders`).
- Failures keep quota and baselines intact: a failed, timed-out or
  unavailable render is a failed check (logical check released, no
  observation, health `degraded`). A render that yields no prices is
  `extraction_empty`; browser time used is still charged. The outcome is
  `watches.render_status`; `watches.rendered` marks pages checked through
  the browser.
- Concurrency: the check locks its source `FOR NO KEY UPDATE` (still one
  check per source at a time) so the budget transaction, which runs on a
  second connection, can insert rows that reference the source.

## Not built yet (deferred by plan)
- Research/admin routes still use the shared admin token (no staff role).
- Billing checkout/webhooks (interface only), add-on purchase endpoint,
  history limits on the feed, delivery of `usage.alert` and
  `subscription.plan_changed` outbox messages.
- Discovery UI in the web app; product and changelog extraction; gzip
  sitemaps; renderer pool (one page at a time per container today).
- Billing, digests,
  S3/R2 evidence storage and retention pruning, web dashboard beyond a
  placeholder page.
