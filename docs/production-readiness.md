# compeior: current standing and production readiness

*Assessment of 23 December 2026, branch `dev` with the beta essentials (PR #5)
merged. Based on the code, a full test run and checks against the live site.
It replaces the assessment of 21 December.*

## Verdict

**The product is ready for a closed beta; its hosting is not.** Account
recovery, deletion, email, monitoring and payments are now built and tested.
What is left is mostly setting things up: a host, an email account, a legal
review and a Stripe account.

| Stage | Ready? | What stands in the way |
|---|---|---|
| Internal demo on this Mac | **Yes** | Nothing |
| Public demo at compeior.vercel.app | **No, down** | The backend tunnel is gone and the site is an old build |
| Closed beta with invited users | **No** | B1 to B4 below |
| Paid launch | **No** | The blockers, then [going-live.md](going-live.md) |

## Scorecard

| Area | Status | Notes |
|---|---|---|
| Core monitoring | 🟢 Ready | Pricing, product and changelog pages; bounded, robots-respecting, immutable evidence |
| Multi-tenant API | 🟢 Ready | Tenant isolation and role checks covered by tests |
| Web app and accessibility | 🟢 Ready | Light and dark themes, WCAG 2.1 A/AA axe checks in both |
| Account lifecycle | 🟢 Ready | Password reset and change, account and workspace deletion, ownership transfer, personal data export |
| In-app notifications | 🟢 Ready | Changes for everyone, usage and billing for owners and admins |
| Email | 🟡 Built, not connected | SMTP or Resend; needs an account, a domain and a test (B2) |
| Observability | 🟡 Built, not connected | Errors, logs, metrics, alert rules, readiness check; needs destinations (B4) |
| Billing | 🟡 Built, never run on Stripe | Checkout, tax, refunds, chargebacks, guarded live mode |
| Legal pages | 🟡 Drafts | Terms, Privacy and Refunds need a lawyer and company details (B3) |
| Assistant (Claude) | 🟡 Built, off | Needs an Anthropic API key and a spend limit |
| Hosting | 🔴 Not ready | API, workers, database and Redis run in Docker on one laptop (B1) |
| Data safety | 🔴 Not ready | No backups; evidence on a local disk (B1) |

## What changed since 21 December

- **Built:** production config guard, retries, retention, readiness checks;
  error tracking, metrics and alert rules; trial expiry; product and changelog
  monitoring; JavaScript rendering; weekly brief emails; checkout, refunds,
  chargebacks and guarded live payments; legal page drafts; frontend CI.
- **Merged from PR #5:** account recovery and deletion, ownership transfer,
  personal data export, in-app notifications.
- **Added with the merge:** SMTP and Resend senders with a test script; a team
  address for contact messages, cost alerts and chargebacks; emailed usage and
  billing notices; saved changes, notifications, invitations and support
  messages in the data export.
- **Fixed with the merge:**
  - Signed-out visitors to the legal pages were sent to sign in. The password
    reset pages had the same fault, so an emailed link would not have worked.
  - A workspace could be deleted while its Checkout page was open, and then
    still be paid for.
  - An account with an unverified address could have revoked invitations sent to
    that address's real owner.

## Quality signals (23 December)

| Check | Result |
|---|---|
| Backend tests (`pytest`) | **404 passed** |
| Frontend unit tests (`vitest`) | **145 passed** |
| Signed-in end-to-end tests (Playwright, axe in light and dark) | **30 passed** |
| Public-page end-to-end tests (3 widths) | **21 passed** |
| TypeScript typecheck, production build | Clean |
| Migrations: up, down, and against the models | Clean, head is `0011` |
| `npm audit --omit=dev` | 0 vulnerabilities |
| Python dependency audit | Not run (`pip-audit` not installed) |
| Real email, real Stripe | **Not tested**: no accounts yet |

The browser tests ran on a slightly older cached Chromium
(`PW_CHROMIUM_PATH`); run `npx playwright install` for the matching one.

## Live site

https://compeior.vercel.app answers, but `/v1/health` returns 502, so nobody can
sign in, and `/terms` returns 404 because the build predates it. It pointed at
the local development database through a temporary tunnel. Leave it down until B1
is done rather than restarting the tunnel.

## Blockers before a closed beta

### B1. Host the backend: Railway, with the website staying on Vercel

The backend is one Docker image run as four always-on processes (API, page-check
worker, scheduler worker, Beat) plus Postgres and Redis. That decides most of it:

| Option | Fit | Why |
|---|---|---|
| **Railway** | **Best now** | Runs the image as it is. Postgres, Redis, private buckets and migrations before deploy in one project. Its MCP server can create services, variables, volumes and buckets, so Claude Code can do most of the setup |
| Render | Good second | Same model. Its MCP server cannot create background workers, and we need three; those go through the dashboard |
| Vercel (Daemons) | Not yet | Could run the workers next to the website, but Daemons are in beta, run in production only, and don't support a project whose root is a subfolder, which ours is |
| AWS, Azure | Later | Both can run it, with far more to set up and maintain. Worth it for enterprise compliance or an existing contract |
| Cloudflare | Partly | Not a natural home for Celery and Postgres. Good for DNS, and R2 for evidence |
| Firebase | No | Built around Firestore and functions; the backend would need a rewrite |

**Cost.** The stack uses about 1 GB of memory and 4% of a CPU when idle on this
Mac. At Railway's rates ($10 per GB and $20 per vCPU a month) that is about $11 a
month, inside the $20 of usage that the $20 Pro plan includes. Staging about
doubles it, and real traffic adds to it. Use Pro: Hobby blocks SMTP and starts
databases without scheduled backups.

*Do:*

1. Create the project with four services from `apps/backend/Dockerfile`, using
   the commands in [operations.md](operations.md). **Exactly one Beat.** Run
   `alembic upgrade head` as the API's pre-deploy command.
2. Add Postgres with point-in-time recovery (about four weeks), and Redis. Do one
   restore drill.
3. Evidence: only the page-check worker writes it, so start with one worker and a
   volume at `/data/evidence`. Build S3-compatible storage before adding a second.
4. Settings from `apps/backend/.env.production.example`; the API refuses to start
   while an unsafe one is left. Check `COMI_TRUSTED_PROXY_HOPS` with a real request.
5. Point `COMI_API_URL` in Vercel at the API and redeploy the website.
6. Repeat for staging, with its own database.

*Limit:* JavaScript-only pages stay unsupported there at first. The renderer runs
with no network and talks to the worker over a shared socket, which separate
Railway services can't do. Such pages say so in the app. It needs a small server
of its own, or a hosted browser.

### B2. Connect email

The code is done. *Do:* choose a provider, verify the sending domain (SPF, DKIM,
DMARC), set the values in [operations.md](operations.md), "Email", and run
`python scripts/send_test_email.py YOU`. Until then nobody can verify an address,
accept an invitation or reset a password.

### B3. Legal pages

*Do:* have a lawyer read `/terms`, `/privacy` and `/refunds`, then set the five
`NEXT_PUBLIC_LEGAL_*` and `NEXT_PUBLIC_SUPPORT_EMAIL` values. Until then each page
says it is a draft. Google also needs the privacy page to publish the sign-in
consent screen.

### B4. Connect the monitoring

*Do:* set `COMI_SENTRY_DSN`; point an uptime monitor at `/v1/health/ready`; send
the rules in `infra/monitoring/alerts.yml` to an address somebody reads.

## Before taking real payments

Follow [going-live.md](going-live.md). The billing code has never run against a
real Stripe account, so the test-mode pass comes first.

## Decisions for you

- **Free trials.** Deleting a workspace, or handing it to somebody else, lets its
  owner start another free trial. Accept that, or let the new workspace inherit
  the old trial's end date.
- **Confirming a change.** Every change waits for a second check, which delays a
  daily Starter alert by a day.
- **Sign-up** reveals that an email address already has an account.

## Smaller items

- Add the Playwright suites, a linter and a Python dependency audit to CI.
- Create the `/bot` page that the crawler's user agent links to.
- Record the cost of paste-and-analyze.
- Offer an export of a whole workspace; the current one covers a person's data.
- Sign-in: add the Google redirect URI for the final domain and test Microsoft by
  hand.
- Secrets: create new ones for production, never reuse development ones, and keep
  them in the host's store.
- Merge `dev` into `main`.

## Recommended path

1. **Staging on Railway** (B1), with email (B2) and monitoring (B4).
2. **Closed beta** on production once the legal pages are in force (B3). Watch
   costs and source health in the operator console.
3. **Stripe test-mode pass**, then live payments.

## Sources for hosting

Railway: [pricing](https://docs.railway.com/reference/pricing/plans),
[MCP server](https://docs.railway.com/ai/mcp-server),
[point-in-time recovery](https://docs.railway.com/volumes/point-in-time-recovery),
[pre-deploy command](https://docs.railway.com/deployments/pre-deploy-command),
[buckets](https://docs.railway.com/storage-buckets),
[outbound SMTP](https://docs.railway.com/networking/outbound-networking).
Render: [MCP server](https://render.com/docs/mcp-server),
[pricing](https://render.com/pricing).
Vercel: [Daemons](https://vercel.com/docs/daemons). Read on 23 December 2026.
