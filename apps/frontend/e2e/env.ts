/** Shared settings for the end-to-end stack: a fixture server, the API on a
 * throwaway *_e2e database, and a production build of the web app. All ports
 * differ from the local dev stack so both can run at once. */
import { randomBytes } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
export const BACKEND = path.join(ROOT, "apps/backend");
export const PYTHON = process.env.E2E_PYTHON ?? path.join(ROOT, ".venv/bin/python");

export const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 3100);
export const API_PORT = Number(process.env.E2E_API_PORT ?? 8011);
export const FIXTURE_PORT = Number(process.env.E2E_FIXTURE_PORT ?? 8910);

export const WEB_URL = `http://localhost:${WEB_PORT}`;
export const API_URL = `http://127.0.0.1:${API_PORT}`;
export const FIXTURES = `http://127.0.0.1:${FIXTURE_PORT}`;
export const DATABASE_URL = process.env.E2E_DATABASE_URL ?? "postgresql+psycopg://comi:comi@localhost:5433/comi_e2e";

/** Overrides every key of apps/backend/.env so the e2e API never touches the
 * dev database. Secrets are random per run and never written to disk. */
export function apiEnv(): Record<string, string> {
  return {
    COMI_DATABASE_URL: DATABASE_URL,
    COMI_SECRET_KEY: randomBytes(48).toString("base64url"),
    COMI_ADMIN_TOKEN: randomBytes(32).toString("base64url"),
    COMI_PUBLIC_API_URL: WEB_URL,
    COMI_POST_LOGIN_REDIRECT: `${WEB_URL}/app`,
    COMI_COOKIE_SECURE: "false",
    COMI_INLINE_CHECKS: "true",
    COMI_RATE_LIMIT_STORAGE: "memory://",
    COMI_ALLOW_PRIVATE_HOSTS: "127.0.0.1",
    COMI_HOST_FETCH_RATE: "", // every fixture page is on one host
    COMI_EVIDENCE_DIR: path.join(ROOT, "apps/frontend/test-results/e2e-evidence"),
    COMI_LOGIN_RATE_PER_IP: "10000/minute",
    COMI_LOGIN_RATE_PER_EMAIL: "10000/minute",
    COMI_MANUAL_CHECK_RATE_PER_WATCH: "10000/hour",
    // Billing is on, with a key no Stripe account has: specs stub the calls
    // that would reach Stripe, and the developer's own key is never used.
    COMI_STRIPE_SECRET_KEY: "sk_test_e2e_not_a_real_key",
    COMI_STRIPE_WEBHOOK_SECRET: "whsec_e2e_not_a_real_secret",
    COMI_STRIPE_PRICES: "price_e2e_starter=plan:starter@1,price_e2e_growth=plan:growth@1,price_e2e_seat=addon:extra_seat@1",
    COMI_STRIPE_PORTAL_CONFIGURATION: "",
    COMI_TRIAL_ORGS_PER_USER: "1",
    COMI_OIDC_GOOGLE_CLIENT_ID: "",
    COMI_OIDC_GOOGLE_CLIENT_SECRET: "",
    COMI_OIDC_MICROSOFT_CLIENT_ID: "",
    COMI_OIDC_MICROSOFT_CLIENT_SECRET: "",
  };
}
