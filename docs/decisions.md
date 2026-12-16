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

## Not built yet (deferred by plan)
- Research/admin routes still use the shared admin token (no staff role).
- Billing checkout/webhooks (interface only), add-on purchase endpoint,
  history limits on the feed, delivery of `usage.alert` and
  `subscription.plan_changed` outbox messages.
- MON-02 discovery (sitemap/RSS), browser rendering, billing, digests,
  S3/R2 evidence storage and retention pruning, web dashboard beyond a
  placeholder page.
