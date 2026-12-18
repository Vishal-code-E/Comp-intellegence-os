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

## One-box analysis
- `/v1/analyze` and `/v1/analyze/track` use the shared admin token like the
  other prototype routes; the Next.js server adds it, so it never reaches the
  browser. **OPEN:** before opening the box to the public it needs real auth
  or per-IP rate limits, since each request can make up to 4 outbound fetches.
- **OPEN, name lookup:** a typed name is resolved by guessing
  `<name>.com/.io/.ai/.co/pricing`. It misses brands whose domain differs from
  their name. A search API would fix that but adds a paid dependency.
- Pasted text and HTML are analyzed but cannot be tracked (no URL to
  re-check); the UI asks for the link instead.

## Not built yet (deferred by plan)
- DEV-01 auth, RBAC and tenant API routes; research routes use a shared
  admin token instead.
- MON-02 discovery (sitemap/RSS), browser rendering, billing, digests,
  S3/R2 evidence storage and retention pruning, web dashboard beyond a
  placeholder page.
