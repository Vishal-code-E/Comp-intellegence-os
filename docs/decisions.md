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
- Pricing, product and changelog suggestions can all be monitored.

## Product and changelog pages
- `public_sources.adapter` is the page type (`pricing`, `product`,
  `changelog`). The same address can be watched once per type. Fetching,
  robots, budgets, evidence, two-check confirmation and delivery are shared;
  only extraction (`extract/pages.py`) and comparison (`diff.py`) differ.
- **Changelog**: one entry per dated or versioned heading (title, date). A
  new entry is a `release` event. Entries that leave the page, older entries
  that slide into view, edited notes and corrected titles are not events.
- **Product**: one entry per titled section (heading and first sentence).
  Added, removed or reworded sections are `feature_change` events; more than
  eight at once is reported as one "page reworked" event.
- Each entry is confirmed on its own, so a page that changes before every
  check still confirms what stayed.
- Deterministic heuristics, no LLM. Relative dates ("2 days ago") are not
  read as dates, and a page with no entries is `extraction_empty`.

## Trials
- A trial without a paid subscription ends at its cycle end: checks,
  discovery and analysis pause (`trial_ended`), reads and data stay. It
  resumes when the workspace subscribes, or when the period end is moved.
- Owners get `trial.ending` (3 days before) and
  `trial.ended` emails, once per end date. `COMI_TRIAL_EXPIRY_ENABLED=false`
  restores rolling trials.

## Weekly brief email
- `comi.weekly_briefs` runs hourly and queues on Mondays from
  `COMI_WEEKLY_BRIEF_HOUR_UTC`, for the previous Monday to Sunday (UTC). One
  email per member and week (unique key), to active members with a verified
  address who have not opted out in Settings (on by default).
- Not queued without a sender, while billing is paused, without monitored
  pages, or more than 24 hours late, so connecting a provider never releases
  a backlog of old briefs.

## Email and notifications
- **Two readers of one outbox.** Change, usage and billing events become in-app
  notifications (`inbox.py`), and usage and billing ones are also emailed to
  owners and admins. Complete emails and messages for the team are sent by the
  relay (`outbox.py`). A topic belongs to one of them only.
- **SMTP or Resend.** SMTP keeps the choice of provider open; Resend is there
  because some hosts block SMTP. Neither falls back to an unencrypted
  connection.
- Each row is committed after it is sent, so a crash repeats one message at most.
- Errors in the log carry the provider's code, never the address.

## Account and workspace deletion
- **Account.** The user row stays, anonymized, so audit logs keep a reference.
  Email, name, password, identities, saved changes, notifications, queued and
  sent emails and the address on old invitations go at once. The email that
  confirms the deletion, and messages to support, stay about 30 days.
- **An unverified address proves nothing.** Signing up with somebody else's
  address gives no access to that person's invitations or messages, in the
  export or by deleting the account.
- **Billing first.** A live subscription must be canceled before its workspace
  is deleted. An open Checkout page is closed at Stripe; if it was just paid,
  the payment is applied and the deletion refused.
- **A deleted workspace is marked, not erased**: its rows stay for ledgers and
  billing records.
- **OPEN, free trials:** deleting a workspace, or giving it to somebody else,
  frees the owner's one free trial, so a person can start another. Options:
  accept it (a new email address already gets around the limit), or let the new
  workspace inherit the old trial's end date.

## Browser rendering
- A check renders only when the page type's extractor finds nothing in the
  plain HTML and the page is a JavaScript shell (scripts plus an empty app
  root or a "requires JavaScript" noscript) or carries a client framework's
  markers (a server-rendered frame around content loaded later). The rendered HTML then goes through the
  same extraction, observation, diff and confirmation path as plain HTML.
- Isolation: Chromium runs in a separate `renderer` container with no
  network (`network_mode: none`), read-only root, all capabilities dropped,
  `no-new-privileges`, a seccomp profile (`infra/chromium-seccomp.json`,
  Chromium's own sandbox stays on), 768 MB memory, 160 pids. Every request
  the page makes crosses a Unix socket to the HTTP worker, which applies
  URL safety, DNS pinning and robots to each one. The private-host fixture
  allowlist is always off for browser work. Downloads, service workers,
  WebSockets, non-GET requests, subframes and images/fonts/media are refused.
- Paste-and-analyze renders at most one page per analysis, waits up to 8 s
  for the renderer, and charges the same browser-seconds budget.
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
  observation, health `degraded`). A render that yields nothing is
  `extraction_empty`; browser time used is still charged. The outcome is
  `watches.render_status`; `watches.rendered` marks pages checked through
  the browser.
- Concurrency: the check locks its source `FOR NO KEY UPDATE` (still one
  check per source at a time) so the budget transaction, which runs on a
  second connection, can insert rows that reference the source.

## Billing (DEV-05, Stripe)

- **Provider seam.** Routes call `BillingGateway`; everything Stripe-specific
  is in `comi_worker/stripe_billing.py`, and the only code that calls Stripe
  is `SdkStripeApi` (the official SDK). Tests swap in a fake API but use the
  real webhook verification. With no key, billing answers 503.
- **Live mode** is an explicit choice. A live key starts only with
  `COMI_STRIPE_LIVE_PAYMENTS=true`, in production, with webhook secret, prices,
  portal, a tax decision and terms consent (`production.live_problems`). The
  switch with a test key is refused too, so a site meant to be live cannot
  hand out plans for test cards.
- **Test and live never mix.** Events of the other mode are ignored, and a
  database with billing records of the other mode sells nothing (503
  `billing_mode_mismatch`): production needs its own database.
- **Tax** (`COMI_STRIPE_TAX=automatic`): Stripe Tax adds it at checkout and to
  renewals, and buyers can enter a tax ID. Prices in the app are before tax.
- **Terms.** Live checkouts require accepting the terms and refund policy,
  which Stripe records as evidence for disputes. Legal pages stay marked as
  drafts until the company details are set.
- **Prices.** `COMI_STRIPE_PRICES` maps each provider price ID to a plan or
  add-on *version*. The mapping is recorded in `provider_prices` and a price
  never changes target, so retired prices keep resolving. An unmapped price
  fails the event (stored, retried) instead of guessing.
- **Webhooks.** The signature and a 5-minute replay window are checked with
  Stripe's library before anything is stored. Each event is stored once
  (`billing_events`, unique per event ID, with its body) and processed at
  most once under a row lock; failures are recorded and answered with 500 so
  Stripe redelivers, and `comi.retry_billing_events` retries them.
  Processing uses only the event body; only refunds and chargebacks make an
  API call, because they name a payment and not its invoice.
  The route is public, so it reads at most 1 MB. Two signing secrets are
  accepted during a rotation. Without a secret nothing can be bought.
- **Order.** Subscription events are applied as whole snapshots and ordered
  by event time (`subscriptions.provider_synced_at`). An older snapshot is
  ignored and a repeat changes nothing. Snapshots read from Stripe's API
  (after an upgrade, or by the hourly `comi.reconcile_billing`) are stamped
  with our clock rounded down to the second, because event times are whole
  seconds. Invoices are tracked per invoice (`billing_invoices`), and `paid`
  is final, so a late "payment failed" for a paid invoice changes nothing.
- **Entitlements follow verified provider state only.** Checkout completion
  links the Stripe IDs, but the plan changes only when a subscription
  snapshot is `active`/`trialing`/`past_due` (`incomplete` is ignored).
  Add-on entitlements are made equal to the subscription's add-on item
  quantities (end-dated and re-granted, never edited). On a
  Stripe-managed subscription, add-ons granted any other way are replaced
  by the provider's quantities.
- **Upgrades** on a live subscription change the plan item now with
  `proration_behavior=always_invoice` and `payment_behavior=pending_if_incomplete`.
  Stripe applies the change only once it is paid, and our limits change
  from Stripe's response. If the payment needs the customer (e.g. 3-D
  Secure), the hosted invoice URL is returned and nothing changes. Without a
  subscription, upgrades and add-ons go through Checkout.
- **Downgrades** keep the Step 2 selection flow. With a live subscription a
  Stripe subscription schedule switches the price at the period end with no
  proration, carrying add-ons over; cancelling the change releases the
  schedule. When Stripe's snapshot shows the lower plan, our scheduled change
  (with the owner's selection) is applied. A lower plan that arrives without
  one (e.g. changed in the Stripe dashboard) is applied at once with the
  disclosed rule and audited as `billing.provider_initiated_downgrade`,
  since Stripe already charges the lower price.
- **Payment failure.** Grace starts at the first failure of the oldest
  unpaid invoice (or when Stripe reports `past_due`) and lasts
  `COMI_PAYMENT_GRACE_DAYS` (7). During grace checks run and every page shows
  a banner. After it, and when the subscription is canceled or paused, new
  scheduled checks, manual checks and discovery stop (409 `billing_paused`).
  Reads, data, members and watches are kept, and paying the invoice resumes
  them. Grace start and recovery are audited and written to the outbox.
- **One live subscription per org.** A second live Stripe subscription for
  the same org is not merged: it is ignored, audited and sent to the outbox
  for staff to resolve.
- **One payable checkout per org.** Starting a checkout first closes earlier
  open ones at Stripe (each lives 35 minutes at most). If one was paid in the
  meantime it is applied and the request answers 409 `checkout_already_paid`.
- **Returning from Checkout proves nothing.** The page asks
  `billing/checkout/confirm`; the server looks up its own latest checkout at
  Stripe. This also covers a late webhook, and `comi.reconcile_billing` settles
  checkouts whose webhook never came.
- **Retries cannot charge twice.** The web app sends an `Idempotency-Key` per
  purchase and keeps it until it gets a definite answer. Stripe's own key is
  derived from it, so it survives a timeout; if Stripe already did the work,
  its state is applied and the answer is 409 `change_already_submitted`.
- **Chargebacks** (`billing_disputes`) pause checks at once, without grace,
  while open and after they are lost, and block purchases. Winning lifts it;
  after a loss the subscription must be canceled and bought again. Bank
  inquiries (`warning_*`) are only recorded. Refunds and lost chargebacks are
  taken off revenue. One we can't match to an invoice stays a failed event,
  which alerts staff.
- **Checkout limits.** Cards and card wallets only (bank debits can bounce
  days later), full billing address for the bank's address check, no currency
  conversion, and only the current version of a plan is sold. Purchases are
  rate limited per org (`COMI_BILLING_RATE_PER_ORG`).
- **Free trials.** A person can own one unsubscribed trial workspace
  (`COMI_TRIAL_ORGS_PER_USER`). New email addresses still get around this;
  stopping that needs email verification before a trial, once email is sent.
- **Card data** is only entered on Stripe-hosted pages (Checkout, Portal,
  hosted invoice). The API never receives it, and webhook bodies are not
  logged. Stored event bodies do contain the billing email and name that
  Stripe includes in invoices; they are cleared after 90 days
  (`COMI_RETENTION_BILLING_PAYLOAD_DAYS`).
- **Portal.** Plan switching is off in the configuration that
  `scripts/stripe_setup.py` creates, so downgrades keep the selection flow. Payment methods, invoices
  and cancellation stay there.
- **Not verified against Stripe.** No Stripe test account was available
  while building this, so the request parameters (Checkout, subscription
  update, subscription schedules with `duration`) are tested against a fake
  only. Do one end-to-end run with `stripe listen` and test cards before
  relying on it.

## Operator cost console economics

- **Revenue** is the sum of paid invoices in the window, tax excluded
  (`total - total_excluding_tax`), integer minor units, USD only (others are
  counted, not converted). **Cost** is the resource ledger's estimate
  allocated to the organization, renders included and shown separately.
  **Gross margin** is revenue minus cost, as a percentage of revenue (none
  without revenue). Payment fees, refunds, support and other costs are not
  included yet, so this is an upper bound.
- **Cost by plan** groups organizations by their latest subscription's plan.
- **Cost alert**: an organization's allocated cost since its current cycle
  started is above `COMI_COST_ALERT_SHARE_PCT` (20%) of its monthly price
  (plan plus add-on units). It is shown live in the console and queued once
  per organization and cycle as `admin.cost_alert` by `comi.cost_alerts`
  (hourly) and emailed to `COMI_TEAM_EMAIL`.
- **Audit.** Pausing and resuming a source both require a reason and are
  audited with the actor (staff user, or the admin token) and request ID.
  Reading the console is not audited.

## Compeior web app (frontend)

The approved design (prototype and Phase 1 screens) is built into
`apps/frontend` as a real marketing site and a real application on the API.
The earlier browser-only demo (`/demo`, sample data, `/system`) was removed:
every signed-in screen reads and writes through `/v1`.

- **Routes**: public `/` (home), `/contact`, `/login`, `/register[?plan=]`,
  `/verify-email`, `/invites/accept`. Signed in: `/app` (picks the last
  workspace), `/onboarding`, `/orgs/{id}/overview|watchlist|watchlist/{watchId}|
  setup|feed|feed/{eventId}|brief|saved|team|usage|billing|audit|settings`,
  `/admin` (staff). The session gate (`proxy.ts`) covers the signed-in
  routes; public pages handle a missing session themselves and are never
  sent to "session ended".
- **Shell**: 238px sidebar (205px below 1131px), drawer below 981px,
  breadcrumbs, workspace switcher over the user's memberships, account
  menu. The Audit log link shows for Owners and Admins only (the API
  enforces it).
- **Tokens**: prototype values kept in `globals.css` and mapped to Tailwind
  (`navy`, `ink`, `cobalt`, `glacier`, `mist`, `line`, `steel`, …) with the
  prototype's breakpoints. Light only. Phase 1 component specs: 16px panels,
  `.flag` badges, `.notice` alerts, table headers, 47px inputs.
- **Honest states**: no screen shows invented data. The homepage product
  picture and use-case cards are static illustrations, labelled as such.
  Mail is described as queued, never sent (invites, verification); the
  contact form says "received". Unsupported actions say they aren't
  available (password change, ownership transfer).

New API (all tenant-scoped, RBAC-checked, CSRF on writes):

- `GET /v1/orgs/{id}/events/summary?days=1..90`: whole UTC days including
  today, the previous window's total, counts by type and competitor, and a
  zero-filled daily series. Feeds the overview metrics, sparkline, donut
  and the weekly brief.
- `GET /v1/orgs/{id}/saved`, `GET …/saved/ids`, `PUT|DELETE …/saved/{event_id}`:
  personal bookmarks (per user and workspace, max 500, idempotent; only
  events in the workspace's feed). Table `saved_events` (migration 0008).
- `GET /v1/orgs/{id}/audit?action=&cursor=&limit=`: Owner/Admin, newest first,
  keyset cursor; details are an allowlist of scalar keys (no request IDs,
  tokens or free text from other tenants). Index `ix_audit_logs_org_created`.
- `PATCH /v1/orgs/{id}` (rename, Owner/Admin, audited) and `PATCH /v1/auth/me`
  (display name, audited).
- `POST /v1/contact`: public, rate limited per IP and per email
  (`COMI_CONTACT_RATE_PER_IP`, default 5/hour), stored in the outbox as
  `support.contact` and emailed to `COMI_TEAM_EMAIL`.
- Stripe Checkout and the portal now return to `/orgs/{id}/billing`;
  `/orgs/{id}/usage?billing=…` redirects there for old sessions.

Paste-and-analyze (ported from the `claude/project-thread-hs5ar4` branch):

- **One box, three inputs.** A link or bare domain; a competitor name; or the
  pricing section pasted as text or HTML. The server classifies the input.
  Pasted text is turned into plan cards for the existing pricing extractor,
  so all three go through the same extraction as monitoring.
- **Names.** `name.com`, `.io`, `.ai` and `.co` are checked in DNS (public
  addresses only, no page fetched). One match is analyzed; several are
  returned as `status: "choose"` for the user to pick; none asks for a link.
  Guessing domains is a convenience, not a claim: the user confirms the site.
- **Bounds.** Each analysis shares one `RequestBudget` (12 requests,
  25 seconds), robots.txt included. Robots and address rules are the
  monitoring ones, so analysis never reads a page monitoring would refuse.
  Link and name inputs are rate limited per organization (30/hour) and
  refused while billing has paused checks, like discovery; pasted text
  never fetches, so it is always allowed and unlimited.
- **Stateless.** Results are not stored. Analysis fetches are not recorded
  in the usage or resource ledgers (they are small and rate limited); this
  is a known gap in cost accounting.
- **Tracking** has no endpoint of its own: the app reuses an active
  competitor on the same site, or creates one (Owner/Admin), then creates
  the watch (Owner/Admin/Analyst). Entitlements, quotas, robots and
  duplicate checks apply as usual. Pasted input can't be tracked.
- **Home.** The workspace opens on the Assistant, shown as "Assistant" in the
  sidebar; its route stays `/orgs/{id}/analyze` (`/orgs/{id}`, `/app`, the
  workspace switcher and accepted invites land there).

Screens and what they call:

- **Overview**: summary + recent events + saved IDs.
- **Watchlist / page history**: watches, usage, manual check, pause,
  resume, archive; `GET /watches/{id}` and events filtered by watch.
- **Find pages** (MON-02): pick or create a competitor (with website),
  `POST /competitors/{id}/discover`, poll the job, select
  candidates (already-watched pages are marked), server projection
  (`POST /usage/preview`), then create watches with per-page idempotency
  keys so a retried confirm never duplicates. Fallback: enter addresses.
- **Change feed / evidence**: filters in the URL (type, competitor, dates,
  confidence), save toggles, source health; before/after observations,
  source, location, confidence, captured values.
- **Weekly brief**: built in the browser from the summary and every event in
  the window (`lib/brief.ts`, no invented lines), printable to PDF. The
  Monday email is built on the server (see "Weekly brief email").
- **Team, Usage, Billing, Audit log, Settings, Admin**: existing endpoints
  plus the new ones above.

Visual differences from the Phase 1 screens: notifications are a bell in the
header, not a page; no "All screens"/preview role switcher (roles come from
the session); the evidence page shows captured values in a disclosure;
fictional names in marketing illustrations; the workspace switcher lists
real memberships.

## Not built yet (deferred by plan)

- Gzip sitemaps; renderer pool.
- History limits on the feed; email or chat alerts for single changes (they are
  in the app at once and in the weekly brief).
- Export of a whole workspace. The personal export covers one person's data.
- S3/R2 evidence storage and evidence retention.

## Open before taking real payments

The code supports real payments; the steps that need a person (business
details, tax, legal review, a test-mode pass, switching on) are in
[going-live.md](going-live.md). Known limits:

- **Invoicing**: Stripe's invoices and receipts only. No annual or enterprise
  contracts. Credit notes are not processed.
- **Refunds and disputes** are handled in the Stripe dashboard; the app follows.
- **Payment fees** are not deducted from revenue in margins.
