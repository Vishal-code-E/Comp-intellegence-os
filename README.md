# Comi: competitor intelligence research prototype

Phase 1 of the Competitor Intelligence SaaS spec (v0.1): an instrumented
research prototype for the R&D gate. Deterministic collection, extraction
and change detection; no mandatory LLM calls; no CAPTCHA or robots bypass.

## Layout

```
apps/
  frontend/              Next.js web app: Compeior marketing site and the signed-in application
  backend/               Python backend (one installable project)
    api/                 FastAPI (comi_api): auth, tenant API, plans/usage, research/admin routes
    worker/              collection, extraction, events, scheduler, plans/quota logic, Celery (comi_worker)
    core/                settings, DB session, SQLAlchemy data model (comi_core)
    contracts/           API contracts (pydantic) + exported JSON Schema and openapi.json (comi_contracts)
    migrations/          Alembic migrations (append-only triggers, seed plans/rate card)
    tests/               unit + integration tests; tests/fixtures: fictional pages, robots.txt, labels
    scripts/             contract export, benchmark/ (trial runner, summary, extraction accuracy)
    pyproject.toml, alembic.ini, Dockerfile, .env.example
docker-compose.yml       local stack (Postgres, Redis, API, worker, beat, fixture server)
infra/                   deployment notes
docs/rd/                 R&D protocol, inventory template
docs/decisions.md        decisions taken and open questions
```

Backend commands (`pip`, `pytest`, `alembic`, scripts) run from `apps/backend`;
frontend commands (`npm`) run from `apps/frontend`.

## What works

| Spec item | Where |
|---|---|
| MON-01 URL validation, SSRF controls, robots.txt, source registry | `safety.py`, `robots.py`, `pipeline.register_source` |
| MON-03 HTTP fetch: timeouts, conditional GET, bounded bytes/redirects, retries with jitter | `fetch.py` |
| MON-04/05 pricing extraction (JSON-LD + card heuristics), normalization, evidence location, confidence | `extract/pricing.py`, `normalize.py` |
| Product and changelog pages: titled sections and dated or versioned entries, compared and confirmed one by one | `extract/pages.py`, `extract/adapters.py`, `diff.py` |
| Account recovery, deletion and personal data export; in-app notifications; email over SMTP or Resend | `routes/account.py`, `export.py`, `comi_api/lifecycle.py`, `inbox.py`, `outbox.py`, `mail.py`, `team_mail.py` |
| Trial expiry with reminder emails; weekly brief email per member | `lifecycle.py`, `mail.py`, `briefs.py` |
| MON-06 immutable observations, normalized hash, content-addressed evidence | `pipeline._observe`, `evidence.py`, DB triggers |
| MON-07 diff, classification, confirmation over consecutive checks | `diff.py`, `pipeline._evaluate` |
| MON-08 once-per-watch delivery via outbox; failures are health status | `pipeline._deliver` |
| Shared fetch per source/slot, leases, quota reservation, usage ledger | `scheduler.py`, `quota.py` |
| Resource ledger, versioned rate card, equal-share cost allocation | `ledger.py` |
| DEV-01 auth (email/password, Google, Microsoft OIDC), sessions, CSRF, rate limits | `comi_api/routes/auth.py`, `oidc.py`, `accounts.py`, `security.py` |
| DEV-01 tenancy, RBAC, seats/invites, entitlements, idempotency, audit logs | `comi_api/deps.py`, `tenancy.py`, `entitlements.py`, `idempotency.py`, `routes/` |
| Plans, add-ons, effective limits, projected checks, usage alerts, downgrades, browser/cost guardrails | `comi_worker/plans.py`, `projection.py`, `alerts.py`, `lifecycle.py`, `guardrails.py`, `comi_api/routes/subscription.py` |
| MON-02 page discovery: sitemaps, robots sitemaps, RSS/Atom, navigation, common paths; ranked suggestions with reasons | `discovery.py`, `comi_api/routes/competitors.py` |
| Browser rendering for JavaScript-only pages: isolated network-less Chromium, per-page limits, browser-seconds budget, per-render ledger | `render.py`, `render_check.py`, `browser_worker.py`, `Dockerfile.renderer` |
| Billing (Stripe): hosted Checkout, Customer Portal, add-ons, prorated upgrades, cycle-end downgrades, verified idempotent webhooks, payment grace then paused checks | `comi_worker/billing.py`, `stripe_billing.py`, `comi_api/routes/billing.py` |
| Compeior web app: marketing site and contact form; signed-in app with overview, watchlist and page history, page discovery, change feed and evidence, weekly brief, saved changes, team, usage, billing, audit log, settings | `apps/frontend/src/app`, `src/components/{shell,signals,setup,watch,usage,marketing}` |
| Paste-and-analyze: one box for a pricing link, a competitor name (name.com/.io/.ai/.co checked in DNS) or pasted pricing text/HTML; plans and plain highlights back at once, then "Track price changes" through the competitor and watch API | `comi_worker/analyze.py`, `comi_api/routes/analyze.py`, web `/orgs/{id}/analyze` |
| Workspace API for the app: event summary, saved changes, audit log, workspace rename, profile, contact | `comi_api/routes/events.py`, `workspace.py`, `orgs.py`, `auth.py`, `support.py` |
| Operator cost console: cost by source, organization and plan (render cost separate), revenue and gross margin, retry rate, shared savings, queue health, cost alerts, audited source pause/resume | `comi_api/routes/admin.py`, `comi_worker/economics.py`, web `/admin` |

## Develop in VS Code

```
git clone https://github.com/Vishal-code-E/comp-intellegence-os.git && cd comp-intellegence-os
code .
python3 -m venv .venv && .venv/bin/pip install -e "apps/backend[dev]"   # Windows: .venv\Scripts\pip
cp apps/backend/.env.example apps/backend/.env
docker compose up -d postgres redis
docker compose exec postgres createdb -U comi comi_test
docker compose run --rm migrate
cd apps/backend
COMI_DATABASE_URL=postgresql+psycopg://comi:comi@localhost:5432/comi_test ../../.venv/bin/pytest
```

In VS Code, pick `.venv` as the Python interpreter (Command Palette, "Python: Select
Interpreter"). The Python and Docker extensions are recommended. Start
the full stack with `docker compose up api worker beat fixtures`; the API
runs on http://localhost:8000/docs. Frontend:

```
cd apps/frontend && npm install
COMI_API_URL=http://localhost:8000 COMI_ADMIN_TOKEN=<same as backend .env> npm run dev   # http://localhost:3000
```

`/` is the public Compeior site (works without the API); `/contact` posts
to the API. The signed-in app starts at `/app` (set
`COMI_POST_LOGIN_REDIRECT=http://localhost:3000/app`). Frontend checks:
`npm run typecheck`, `npm test` (Vitest), `npm run build`,
`npm run e2e:public` (Playwright on the public pages at 390, 768 and 1366px,
no API needed) and `npm run e2e` (full stack: API, Postgres, fixtures; set
`E2E_DATABASE_URL` if your test Postgres isn't `comi:comi@localhost:5433`,
and `PW_CHROMIUM_PATH` to reuse an installed Chromium).

Without Docker, run the backend from `apps/backend` with its `.env` loaded:
`../../.venv/bin/alembic upgrade head`, then
`../../.venv/bin/uvicorn comi_api.main:app --port 8000` (set
`COMI_INLINE_CHECKS=true` to run checks without Celery/Redis, and
`COMI_COOKIE_SECURE=false` for plain HTTP).

## Run locally (Docker)

```
cp apps/backend/.env.example apps/backend/.env
docker compose up -d postgres redis
docker compose run --rm migrate
docker compose up api worker beat fixtures renderer
```

The `renderer` service runs Chromium with no network and talks to the worker
over a Unix socket in the `render-socket` volume. Without it, pages that need
JavaScript report `render_unavailable` and nothing is charged.

### Billing in Stripe test mode (optional)

Billing stays off (503 `billing_not_configured`) until a **test-mode** key is
set. A live key is refused outside production; real payments are covered in
[docs/going-live.md](docs/going-live.md). In `apps/backend/.env`:

1. `COMI_STRIPE_SECRET_KEY=sk_test_...` (Stripe dashboard, test mode).
2. From `apps/backend`, with the database migrated:
   `../../.venv/bin/python scripts/stripe_setup.py --apply --write-env .env`.
   It creates one monthly price per plan and add-on at the price in our
   database, and Customer Portal settings with plan switching off (downgrades
   go through the app's selection flow), then sets `COMI_STRIPE_PRICES` and
   `COMI_STRIPE_PORTAL_CONFIGURATION`. Without `--apply` it only checks. It is
   safe to run again and stops if a price in Stripe differs from ours.
3. Forward webhooks to the API (port 8000 with Docker) and put the signing
   secret it prints into `COMI_STRIPE_WEBHOOK_SECRET`; until that is set,
   nothing can be bought:
   `stripe listen --forward-to localhost:8000/v1/webhooks/billing --events checkout.session.completed,checkout.session.expired,invoice.paid,invoice.payment_failed,invoice.voided,charge.refunded,charge.dispute.created,charge.dispute.updated,charge.dispute.closed,customer.subscription.created,customer.subscription.updated,customer.subscription.deleted`

Pay with Stripe's test cards (e.g. `4242 4242 4242 4242`); card details are
only ever entered on Stripe's pages.

Set `COMI_ADMIN_TOKEN` in `apps/backend/.env` to use the research routes, e.g.

```
curl -X POST localhost:8000/v1/research/sources -H "x-admin-token: $TOKEN" \
  -H 'content-type: application/json' -d '{"url": "https://vendor.example/pricing"}'
curl -X POST localhost:8000/v1/research/sources/<id>/checks -H "x-admin-token: $TOKEN"
```

## Tenant API (DEV-01)

Contracts: `apps/backend/contracts/comi_contracts/tenant.py`, exported to
`apps/backend/contracts/schemas/*.json` and `apps/backend/contracts/openapi.json` by
`python scripts/export_contracts.py` (from `apps/backend`). Interactive docs: http://localhost:8000/docs.

### Auth

| Method | Path | Notes |
|---|---|---|
| POST | `/v1/auth/register` | email + password (12-256 chars); sets session cookie; queues a verification email (outbox) |
| POST | `/v1/auth/login` | rate limited per IP and per email (429) |
| POST | `/v1/auth/logout` | revokes the server-side session |
| GET | `/v1/auth/me` | user, identities, memberships, `csrf_token` |
| PATCH | `/v1/auth/me` | `display_name` (blank clears it); audited |
| POST | `/v1/contact` | public; `name`, `email`, `topic`, `message` → 202 `{status: "received", reference}`; rate limited per IP and email; emailed to `COMI_TEAM_EMAIL` |
| POST | `/v1/auth/password/forgot`, `/v1/auth/password/reset` | emails a link that works once, for an hour; always 202, so it does not reveal accounts. A reset ends every session |
| POST | `/v1/auth/password/change` | needs the current password; sets a first one on SSO-only accounts; ends other sessions |
| GET | `/v1/auth/me/export` | the caller's personal data as JSON: profile, sign-in methods, memberships, invitations, sessions, saved changes, notifications, support messages, own actions |
| DELETE | `/v1/auth/me` | `confirm_email` and `password`; 409 `sole_owner`, `subscription_active` or `checkout_already_paid` |
| POST | `/v1/auth/verify-email`, `/v1/auth/verify-email/resend` | signed, expiring token from the email |
| GET | `/v1/auth/{provider}/login` | `google` or `microsoft`; OIDC code flow with PKCE (S256), state, nonce. `?link=true` links the provider to the signed-in account |
| GET | `/v1/auth/{provider}/callback` | validates state, exchanges the code, verifies the ID token (signature, iss, aud, exp, nonce), signs in, 303 to `COMI_POST_LOGIN_REDIRECT` |

Sessions are random tokens in an HttpOnly, Secure, SameSite=Lax cookie
(`comi_session`); only their SHA-256 is stored. Every POST/PATCH/PUT/DELETE
must send the session's CSRF token in `X-CSRF-Token`. Passwords use argon2id.
SSO identities live in `user_identities` and are matched on
(provider, subject), never on email alone. An SSO email is auto-linked to an
existing account only when the provider marks it verified **and** the
existing account's email is verified; otherwise sign in with the existing
method and use `?link=true`. A first SSO sign-in creates a passwordless user,
and only from a verified email.

Provider setup: set `COMI_SECRET_KEY` and the `COMI_OIDC_*` variables (see
`apps/backend/.env.example`); a provider without client ID and secret is disabled (404).
Redirect URI: `$COMI_PUBLIC_API_URL/v1/auth/{provider}/callback`. For Microsoft,
register a multi-tenant app with personal accounts, and add the optional
ID-token claims `email` and `xms_edov`.

### Organizations and team (`{id}` = org ID)

| Method | Path | Roles |
|---|---|---|
| POST | `/v1/orgs` | any signed-in user; becomes Owner; gets the default plan (`COMI_DEFAULT_PLAN_CODE`, Starter) as a trial |
| GET | `/v1/orgs/{id}` | all; effective role, plan, limits, usage |
| GET | `/v1/orgs/{id}/members` | all |
| DELETE | `/v1/orgs/{id}/members/{uid}` | Owner (anyone but the last owner), Admin (analysts and viewers), anyone (themselves) |
| GET, PATCH | `/v1/orgs/{id}/notifications` | all, for themselves; `weekly_brief` on or off. `delivery_available` is false until an email sender is configured |
| GET, POST | `/v1/orgs/{id}/invites` | Owner, Admin; POST reserves a seat (409 `seats_limit_reached`) and emails a token via the outbox |
| DELETE | `/v1/orgs/{id}/invites/{iid}` | Owner, Admin; revokes and releases the seat |
| POST | `/v1/orgs/{id}/transfer-ownership` | Owner; `user_id` of an active member, the caller becomes Admin |
| DELETE | `/v1/orgs/{id}` | Owner; `confirm_name`; 409 while a subscription is live |
| GET, POST | `/v1/orgs/{id}/inbox`, `/inbox/read` | all, their own in-app notifications |
| POST | `/v1/invites/accept` | the signed-in user, whose verified email must match the invite |

### Competitors, watches, checks, events

| Method | Path | Roles |
|---|---|---|
| GET | `/v1/orgs/{id}/competitors[/{cid}]` | all (`?status=active\|archived\|all`) |
| POST, PATCH | `/v1/orgs/{id}/competitors[/{cid}]` | Owner, Admin; competitor limit (409) |
| DELETE | `/v1/orgs/{id}/competitors/{cid}` | Owner, Admin; archives the competitor and its watches |
| GET | `/v1/orgs/{id}/watches[/{wid}]` | all; `render_status` is the outcome of the last check that needed the browser (`rendered`, `render_timeout`, `browser_seconds_exhausted`, …; null for plain HTML) |
| POST | `/v1/orgs/{id}/watches` | Owner, Admin, Analyst; runs MON-01 URL safety + robots (422 if unsafe, disallowed or blocked); page limit, plan minimum interval, projected checks per cycle, one active watch per org/source/profile (409). `page_type`: `pricing` (default), `product` or `changelog` |
| PATCH | `/v1/orgs/{id}/watches/{wid}` | Owner, Admin, Analyst; `interval_seconds`, `status`: `paused`, `active` (resume, re-checks limits and projection), `archived` |
| DELETE | `/v1/orgs/{id}/watches/{wid}` | Owner, Admin, Analyst; archives |
| POST | `/v1/orgs/{id}/competitors/{cid}/discover` | Owner, Admin; 202 + `job_id`. Suggests pricing, product and changelog pages from the competitor's website (bounded crawl, robots respected, cost charged to the org). Never creates watches: approve a suggestion with `POST …/watches`. A queued job is reused; new crawls rate limited per org (429) |
| GET | `/v1/orgs/{id}/competitors/{cid}/discover` | all; `?job_id=` or the latest job for the current website: `status` (`queued`, `completed`, `failed`), `reason`, `candidates` [`{url, page_type, score, reason}`] |
| POST | `/v1/orgs/{id}/watches/{wid}/checks` | Owner, Admin, Analyst; reserves one logical check (409 `quota_exhausted`), queues it, returns 202 + `job_id`; rate limited per watch (429) |
| GET | `/v1/orgs/{id}/events` | all; cursor pagination (`limit`, `cursor`), filters `type` (repeatable), `competitor_id`, `watch_id`, `since`, `until`, `min_confidence` |
| GET | `/v1/orgs/{id}/events/{eid}` | all; before/after observation and extracted field with evidence location |
| POST | `/v1/orgs/{id}/analyze` | all; `input` (link, name, or pasted text/HTML) → `input_kind`, `status` (`complete`, `partial`, `empty`, `blocked`, `not_found`, `invalid`, `choose`), plans, highlights, `source_url`, `website`, `competitor_name`, `candidates` (for `choose`), `can_track`. Nothing is stored. Links and names: robots.txt and address checks, 12 requests / 25 s per analysis, `COMI_ANALYZE_RATE_PER_ORG` (30/hour), 409 `billing_paused` while checks are paused. Pasted text never fetches and isn't limited |
| GET | `/v1/orgs/{id}/events/summary` | all; `days` 1–90 (whole UTC days incl. today): total, previous window total, counts by type and competitor, daily series |
| GET | `/v1/orgs/{id}/saved` · `/saved/ids` | all; the caller's saved changes in this workspace (newest first) or just their IDs |
| PUT / DELETE | `/v1/orgs/{id}/saved/{eid}` | all; save (idempotent, max 500, 404 for events outside the feed) or unsave |
| GET | `/v1/orgs/{id}/audit` | Owner, Admin; `action` prefix, `limit` ≤ 100, keyset `cursor`; allowlisted details only |
| PATCH | `/v1/orgs/{id}` | Owner, Admin; rename (`name`); audited with the previous name |

Conventions: `x-request-id` on every response and error; errors are
`{code, message, request_id, details}`; 401 no session, 403 role or CSRF,
404 missing **or another tenant's** resource (non-members always get 404),
409 entitlement or state conflict, 422 validation (`details` lists the
fields), 429 rate limit with `retry-after`. Mutations accept
`Idempotency-Key`: a repeat with the same body replays the first response
(`idempotent-replayed: true`), a different body gets 422, a request still
running gets 409; 5xx responses are not stored so they can be retried.
Every mutation writes an `audit_logs` row with actor, org and request ID.

Example (cookie jar + CSRF):

```
curl -c jar -H 'content-type: application/json' localhost:8000/v1/auth/register \
  -d '{"email":"me@example.com","password":"a long passphrase"}'   # note csrf_token
curl -b jar -H "x-csrf-token: $CSRF" -H 'idempotency-key: org-1' \
  -H 'content-type: application/json' localhost:8000/v1/orgs -d '{"name":"Acme"}'
```

For local HTTP without TLS set `COMI_COOKIE_SECURE=false`.

### Plans, usage and subscription (Step 2)

Contracts: `apps/backend/contracts/comi_contracts/plans.py`.

| Method | Path | Roles |
|---|---|---|
| GET | `/v1/plans` | any signed-in user; latest version of each plan and add-on |
| GET | `/v1/orgs/{id}/usage` | all; seats (members + pending invites), active pages, competitors, checks committed / reserved / remaining / percent, projected checks per cycle, projected exhaustion date, next reset, alerts sent, browser seconds |
| POST | `/v1/orgs/{id}/usage/preview` | all; read-only what-if: `add: [{interval_seconds, count}]`, `changes: [{watch_id, interval_seconds?, status?}]` → projected checks for this and the next cycle, shortfall, page check, interval violations, and options (checks to cut, add-on packs and price, max new watches, smallest whole-hour interval that fits) |
| GET | `/v1/orgs/{id}/subscription` | all; plan with features, status, cycle (with its real length), grace period, add-ons, effective limits, scheduled plan change (with what it would do), and `billing`: provider, whether a live subscription and portal exist, state `ok` / `grace` / `paused` with reason and message, payment grace end, cancel at period end |
| POST | `/v1/orgs/{id}/subscription/plan-change/preview` | Owner, Admin; what a plan change would keep, pause, slow, suspend and revoke |
| POST | `/v1/orgs/{id}/subscription/plan-change` | Owner; `{plan_code, plan_version?, keep_watch_ids?, keep_member_ids?}`. Downgrade → 201, scheduled for cycle end (replaces an earlier one; with a live subscription Stripe switches the price at the same boundary). Upgrade → `CheckoutOut`: 200 `applied` (live subscription, prorated, paid now), 202 `action_required` + hosted invoice URL (payment needs the customer), or 202 `redirect` + Checkout URL (no subscription yet). 503 `billing_not_configured` without a provider |
| DELETE | `/v1/orgs/{id}/subscription/plan-change` | Owner; cancels the scheduled change (and the provider's schedule) |
| PATCH | `/v1/orgs/{id}/members/{uid}` | Owner, Admin; `status` `active` (re-checks the seat limit) / `suspended`, `role` (non-owners) |

### Billing (DEV-05)

Contracts: `plans.py` (`CheckoutIn`, `CheckoutOut`, `AddonPurchaseIn`, `CheckoutStatusOut`, `PortalOut`, `WebhookAck`, `BillingInfo`).

| Method | Path | Roles |
|---|---|---|
| POST | `/v1/orgs/{id}/billing/checkout` | Owner; `{plan_code?, plan_version?, addons?: {code: qty}}` → 202 `redirect` to Stripe Checkout (plan defaults to the current one). 409 `subscription_exists` when a live subscription exists |
| POST | `/v1/orgs/{id}/billing/checkout/confirm` | Owner; asks Stripe how the workspace's latest checkout ended and applies it → `{status: none\|open\|processing\|complete\|expired}`. Called on return from Checkout |
| POST | `/v1/orgs/{id}/billing/addons` | Owner; `{code, quantity 1–50}`. Live subscription: 200 `applied` (prorated, paid) or 202 `action_required`; otherwise 202 `redirect` to Checkout for the current plan plus the add-on |
| POST | `/v1/orgs/{id}/billing/portal` | Owner; Stripe Customer Portal URL (payment method, invoices, cancellation). 409 `no_billing_account` before the first checkout |
| POST | `/v1/webhooks/billing` | Stripe only; `Stripe-Signature` verified (5-minute replay window) before anything is stored. 400 `invalid_signature`; 200 `{status, outcome, duplicate}`; 500 when stored but not processed (Stripe redelivers) |

While billing pauses an organization (payment overdue past
`COMI_PAYMENT_GRACE_DAYS`, or subscription canceled), manual checks and
discovery answer 409 `billing_paused`, the scheduler skips its watches, and
watches show as `paused` with the reason. Reads, data and members are kept.

### Operator console (platform staff)

Contracts: `admin.py`. Access needs a signed-in user with `users.is_staff`
(granted by an operator in the database, never through the API; tenant
roles, Owner included, grant nothing) or the `x-admin-token` header. Session
changes need the CSRF header. Every pause and resume is written to
`audit_logs` with its reason.

| Method | Path | Purpose |
|---|---|---|
| GET | `/v1/admin/console?days=30` | cost by source (render cost, render ratio, retry rate, shared savings), by organization (plan, revenue, cost, render cost, gross margin, cycle cost against the monthly price, cost alert) and by plan; totals; cost alerts above `COMI_COST_ALERT_SHARE_PCT`; queue health |
| POST | `/v1/admin/sources/{source_id}/pause` | `{reason}`; stops collection for every tenant (watches show `paused`) |
| POST | `/v1/admin/sources/{source_id}/resume` | `{reason}` |

Revenue is paid Stripe invoices, tax excluded, USD only; cost is the
resource ledger's estimate. `comi.cost_alerts` (hourly) also queues one
`admin.cost_alert` outbox message per organization and cycle.

How the limits work:

- **Plans** (Section 06) are seeded as versioned rows (`plans`), separate
  from provider price IDs (`provider_prices`). A subscription points at a
  plan version; its limits are copied into `entitlements` and end-dated,
  never edited, when the plan changes. **Add-ons** (`addons`: extra seat,
  25 page slots, 1,000 standard checks) are their own entitlement rows with a
  quantity. Page slots add pages only, never checks.
  `comi_worker.plans.effective_limits` returns plan plus add-ons.
- **Limit conflicts** are 409 with `details: {metric, limit, current,
  requested}`: `seats_limit_reached` (members + pending unexpired invites,
  checked at invite and at reactivation), `competitors_limit_reached`,
  `active_pages_limit_reached` (create and resume),
  `interval_below_plan_minimum`, `projected_checks_exceed_allowance` (adds
  `shortfall`, `cycle_days`, `next_cycle_days`, `addon.packs_needed`,
  `addon.price_minor`), and `quota_exhausted` for manual checks.
- **Projection** counts ceil(cycle length ÷ interval) checks per watch for the
  real cycle length (28–31 days), for the current and the next cycle, and
  enforces the larger of the two. For example, 50 pages every 6 hours is
  6,000 checks in 30 days and 6,200 in 31. A schedule that does not fit is
  refused on watch create, interval change and resume. The user must schedule
  fewer checks or buy a checks add-on.
- **Checks** are reserved before dispatch (scheduled and manual), under the
  org row lock, keyed by logical check ID. A successful check, including a
  valid 304, commits one unit to `usage_ledger` exactly once. Service-side
  failures release it. Retries are bounded by the fetcher, manual checks are
  rate limited per watch, and `comi.reconcile_reservations` releases
  reservations stuck longer than `COMI_STUCK_RESERVATION_MINUTES`. When the
  quota is exhausted, new checks stop but reads keep working.
- **Alerts** at 70/90/100% (`COMI_USAGE_ALERT_THRESHOLDS`) are evaluated
  inside the reservation transaction, stored once per cycle per threshold
  (`usage_alerts` unique key), and written to the outbox (`usage.alert`).
- **Browser guardrails** (`comi_worker.guardrails`): a finite per-org
  browser-seconds allowance per cycle (`browser_seconds_per_cycle`; no
  allowance means no rendering) and a per-source daily cost cap
  (`public_sources.cost_cap_minor_per_day`, default
  `COMI_SOURCE_DAILY_COST_CAP_MINOR`). Scheduled checks and paste-and-analyze
  both use them.
- **Money** is integer minor units (US cents) everywhere.
- **Billing** goes through `comi_api.billing.BillingGateway`; the Stripe
  adapter (`comi_worker.stripe_billing`) applies verified provider state
  with `comi_worker.billing.sync_subscription`, which calls
  `lifecycle.apply_now` / `apply_change` and keeps add-on entitlements equal
  to the subscription's add-on quantities. See docs/decisions.md.

**Downgrades** take effect at the end of the cycle, applied by
`comi.roll_over_subscriptions` (every 5 minutes), which also advances cycles.
If the owner gave `keep_watch_ids` / `keep_member_ids`, that selection is
used; a selection that does not fit the new plan is rejected with 409
`selection_exceeds_limit` when submitted. Otherwise this disclosed rule
applies (also returned by the API as `rule`):

1. Owners are always kept.
2. Other members are kept by role (admin, analyst, viewer), then by join date,
   earliest first, up to the seat limit. The rest are **suspended, never
   removed**, and keep read access until `grace_until`
   (`COMI_DOWNGRADE_GRACE_DAYS`, 14 by default).
3. Pending invitations keep their seat oldest first while seats remain; the
   rest are revoked.
4. Watches faster than the new minimum interval are slowed to it.
5. Watches are kept oldest first (blocked sources last) up to the page limit.
   The rest are paused with `status_reason = downgrade:<change id>`.
6. While the kept watches still project more checks than the allowance, the
   newest kept watch is paused.

Owners can reactivate suspended members later (PATCH, seat-checked).

### Spec ambiguities and the choices made

1. **Analyst "if granted" (§05).** There is no per-member grant model, so the
   Analyst role itself grants watch management and manual checks; Analysts
   cannot manage competitors or the team.
2. **Plan for new orgs (§06/§08).** Billing is out of scope, so a new org gets
   the latest version of the default plan (Starter) as a 30-day trial (checks pause when it ends unpaid), and its
   entitlements are copied from `plans` into `entitlements`. Upgrades need
   billing (DEV-05) or a manual entitlement change.
3. **Active pages (§06).** Watches count unless `paused` or `archived`;
   `blocked` and `failed` watches still hold a slot until archived.
4. **Min. interval (§06).** Enforced as a floor on `interval_seconds` (409).
   It is not additive, so the smallest active entitlement row wins.
5. **History limit (§06).** Not enforced on the feed yet (90 days / 1–2 years).
6. **Unverified SSO email with no account.** The spec says first SSO sign-in
   creates a user; we refuse (403 `email_not_verified`) when the provider
   does not verify the email, so an unverified address cannot squat an
   account. Microsoft work accounts need the `xms_edov` claim to count as verified.
7. **Verified SSO email vs. an unverified existing account.** Not covered by
   the spec; we refuse to auto-link (409 `account_exists_unverified`) to block
   pre-registration takeover.
8. **Invite acceptance after a downgrade.** A pending invite already holds a
   seat, so it can still be accepted even if usage then exceeds the new cap.
   Nobody is removed; new invites are blocked until usage fits.
9. **Admins and the team.** Admins may invite admins, analysts and viewers
   and remove analysts and viewers. Only Owners remove admins. The Owner role
   cannot be invited; an Owner transfers it.
10. **Events identity.** Change events are shared per public source, so the
    feed item ID (`eid`) is the tenant-private delivery ID. Only confirmed
    events delivered to one of the org's watches are visible.
11. **Idempotency keys** are optional (honored when sent), scoped per user,
    and kept 24 hours. The spec does not say whether they are mandatory.
12. **Manual-check frequency (§06 "bound manual-check frequency")** is a
    per-watch rate limit (`COMI_MANUAL_CHECK_RATE_PER_WATCH`, default 6/hour), not a
    quota of its own. Manual checks use their own fetch slot, so they are not
    shared with other tenants.
13. **Registration reveals existing emails** (409 `email_taken`). Confirm
    whether enumeration protection (always 202 + email) is wanted before launch.
14. **Emails** go through the transactional outbox (docs/operations.md). Rows for
    verification, invites and resets hold the link's token in plain text until
    they are pruned, 30 days after sending; the links expire sooner.

Step 2 (plans, quotas, usage):

15. **Starter's own numbers don't fit 31-day cycles.** 15 pages × daily is
    450 checks in 30 days but 465 in 31. Because we enforce the larger of the
    current and next cycle, and any two consecutive monthly cycles include a
    31-day one, Starter fits 14 daily pages without an add-on. Choose one: keep
    this; size allowances per day (15/day); or enforce only the current cycle
    and let quota exhaustion pause checks late in long months.
16. **Cycles** are calendar months from the subscription start, clamped
    (Jan 31 → Feb 28). A projection counts ceil(cycle ÷ interval) per watch,
    including the first check. Checks already used are not subtracted from the
    steady-state projection; they appear in `projected_cycle_total` and the
    exhaustion date instead.
17. **Downgrade vs. upgrade** is decided by price: a cheaper or equal-price
    plan is a downgrade scheduled for cycle end; a dearer one needs payment
    first. Stripe prorates upgrades and add-ons (`always_invoice`).
18. **Downgrade rule details the spec leaves open**: role order for seats,
    oldest-first for pages, blocked watches last, slowing too-fast watches
    rather than pausing them, revoking excess invites, and a 14-day grace
    period. Read access during grace is Viewer-level, and it ends at
    `grace_until`.
19. **A downgrade selection is re-checked at apply time.** If watches or
    members changed after scheduling, the saved selection is trimmed by the
    same rule rather than failing the renewal.
20. **Add-ons stay** across plan changes until ended. They are recurring
    monthly subscription items; their entitlements follow the quantities on
    the Stripe subscription.
21. **Browser seconds per plan** (Starter 1,080, Growth 7,200, Business
    21,600, Agency 43,200 per cycle) are our placeholders. Section 06 asks for a
    finite ceiling but gives no number. A shared run counts in full against
    each org it served.
22. **The source cost cap** is per UTC day in cents (default 50) from fetch-run
    cost estimates. The spec gives no value or window.
23. **Alerts** are on logical checks only (not seats or pages). Thresholds
    crossed together (a large add-on removed) fire together, once each.
24. **Manual checks above the allowance** are refused (409) even when the
    scheduled projection fits. There is no overage billing.

## Run tests (no Docker)

Needs PostgreSQL 16 reachable at `COMI_DATABASE_URL` (a `comi_test` database).

```
python -m venv .venv && .venv/bin/pip install -e "apps/backend[dev]"
cd apps/backend
COMI_DATABASE_URL=postgresql+psycopg://comi@localhost:5432/comi_test ../../.venv/bin/pytest
../../.venv/bin/python scripts/benchmark/extraction_accuracy.py tests/fixtures/sites/labels.json
```

Tests start the fixture server on 127.0.0.1 and allow-list only that host.
