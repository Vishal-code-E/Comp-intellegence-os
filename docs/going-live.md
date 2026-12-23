# Going live with real payments

The code is ready for live mode but has not yet run against a real Stripe
account. Do the steps in order. Until all of them are done, the API refuses to
start with a live key and names what is missing.

## 1. Prove it in test mode

Follow "Billing in Stripe test mode" in the README, then go through these once,
checking the plan shown in the app after each:

| Try | How | Expect |
|---|---|---|
| Payment | card `4242 4242 4242 4242` | plan active, invoice in the portal |
| 3-D Secure | `4000 0025 0000 3155` | bank step, then active |
| Declined card | `4000 0000 0000 9995` | nothing bought, clear message |
| Leaving Checkout | browser back | "Checkout canceled", nothing charged |
| Upgrade, add-on | in the app | difference charged, limits rise at once |
| Downgrade | in the app | applies at the period end |
| Cancellation | portal | active until the period end |
| Failed renewal, then payment | a Stripe test clock and `4000 0000 0000 0341` | 7-day grace, pause, then recovery |
| Refund | Stripe dashboard | revenue falls in the admin console |
| Chargeback | `4000 0000 0000 0259` | checks and purchases pause |

## 2. Decisions only you can make

- **Company details and legal pages.** `/terms`, `/privacy` and `/refunds` are
  drafts written from how the app works. Have a lawyer read them, the refund
  rules above all. Then set these where the website is built, the date last,
  and redeploy: `NEXT_PUBLIC_LEGAL_ENTITY`, `NEXT_PUBLIC_LEGAL_ADDRESS`,
  `NEXT_PUBLIC_LEGAL_JURISDICTION`, `NEXT_PUBLIC_SUPPORT_EMAIL`,
  `NEXT_PUBLIC_LEGAL_EFFECTIVE_DATE`.
- **Tax.** With a tax adviser, choose `COMI_STRIPE_TAX=automatic` (and add your
  registrations in Stripe Tax) or `none`. Confirm the product tax code the setup
  script uses (`txcd_10103001`, business software as a service).

## 3. Stripe dashboard, live mode

- Activate the account: business details, identity, bank account.
- Turn on two-step login for everyone with access.
- **Public details**: support email, statement descriptor `COMPEIOR`, and the
  terms and privacy URLs. Checkout fails without the terms URL.
- **Billing, failed payments**: retry within 7 days, then cancel the
  subscription. This matches the grace period in the app.
- **Emails**: receipts, failed payments, expiring cards.
- **Radar**: block when the CVC or postcode check fails, ask for 3-D Secure when
  risk is elevated, and turn on alerts for disputes and early fraud warnings.

## 4. Production server

- A stable https address for the API, managed Postgres with backups, and Redis.
  A laptop behind a temporary tunnel will miss payments' webhooks.
- **Its own database.** One that has seen test payments is refused.
- Settings from `apps/backend/.env.production.example`, in the host's secret store.
- Run `alembic upgrade head`.
- Connect an email provider ([operations.md](operations.md), "Email"), or
  customers get no invites or billing notices.

## 5. Create the live prices, portal and webhook

From `apps/backend`, with the production settings and the live secret key in the
environment:

```
python scripts/stripe_setup.py --live --apply --write-env .env.live \
    --webhook-url https://API-HOST/v1/webhooks/billing
```

It creates the prices from the production database, the portal and the webhook,
opens and closes one Checkout page to prove the settings work, and lists
anything missing. Nobody is charged. `.env.live` then holds the webhook secret,
is readable only by you and is ignored by git: copy the values to the secret
store, then delete it.

For the running app, use a **restricted key** (`rk_live_`) rather than the
secret key. It needs write access to Checkout Sessions, Subscriptions,
Subscription Schedules and Customer portal, and read access to Invoices.

## 6. Switch on

1. Set `COMI_STRIPE_LIVE_PAYMENTS=true` with the rest and restart the API,
   workers and beat.
2. `python scripts/stripe_setup.py --live --webhook-url https://API-HOST/v1/webhooks/billing`
   must end with "ready to take payments".
3. Buy Starter with your own card, check the plan, the receipt and the webhook
   deliveries in Stripe, then refund and cancel it in the dashboard.
4. Watch `BillingWebhooksRejected` and Stripe's webhook page in the first days.

## Stopping

To stop selling, unset `COMI_STRIPE_SECRET_KEY` and restart. Existing
subscriptions keep renewing at Stripe, and it retries webhooks for up to three
days, so set the key again within that time. If a key leaks, roll it in the
Stripe dashboard first, then update the setting.
