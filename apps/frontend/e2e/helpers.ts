import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import { BACKEND, DATABASE_URL, FIXTURES, PYTHON } from "./env";

export const PASSWORD = "correct horse battery staple";
export const uid = () => randomUUID().slice(0, 8);
/** A distinct shared source per test: query strings are part of the canonical URL. */
export const fixtureUrl = (path: string) => `${FIXTURES}${path}?run=${uid()}`;

/** Runs the guarded local helper against the e2e database. */
export function devSupport(...args: string[]): string {
  return execFileSync(PYTHON, ["scripts/dev_support.py", ...args], {
    cwd: BACKEND,
    env: { ...process.env, COMI_DATABASE_URL: DATABASE_URL },
    encoding: "utf8",
  }).trim();
}

export async function setFixtureVersion(version: string) {
  const r = await fetch(`${FIXTURES}/__control?scenario=acme&version=${version}`);
  expect(r.ok).toBe(true);
}

export type Session = { email: string; csrf: string };

/** Registers through the API (shares the page's cookie jar), so the page is signed in. */
export async function signUp(page: Page, email = `e2e-${uid()}@example.com`): Promise<Session> {
  const r = await page.request.post("/v1/auth/register", { data: { email, password: PASSWORD, display_name: null } });
  expect(r.status(), await r.text()).toBe(201);
  return { email, csrf: (await r.json()).csrf_token };
}

export async function api<T = any>(page: Page, s: Session, method: "POST" | "PATCH" | "DELETE", url: string, data?: unknown): Promise<T> {
  const r = await page.request.fetch(url, { method, data, headers: { "X-CSRF-Token": s.csrf } });
  expect(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`).toBe(true);
  return r.status() === 204 ? (undefined as T) : r.json();
}

/** Workspace + competitor + one watch, created through the API. */
export async function seedWatch(page: Page, s: Session, path = "/acme/pricing") {
  const org = await api(page, s, "POST", "/v1/orgs", { name: `E2E ${uid()}` });
  const competitor = await api(page, s, "POST", `/v1/orgs/${org.id}/competitors`, { name: "Acme" });
  const url = fixtureUrl(path);
  const watch = await api(page, s, "POST", `/v1/orgs/${org.id}/watches`, { competitor_id: competitor.id, url });
  return { orgId: org.id as string, competitorId: competitor.id as string, watchId: watch.id as string, url };
}

export async function check(page: Page, s: Session, orgId: string, watchId: string) {
  return api(page, s, "POST", `/v1/orgs/${orgId}/watches/${watchId}/checks`);
}

export async function signInWithForm(page: Page, email: string, password = PASSWORD) {
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** axe-core WCAG 2.1 A/AA scan of the current page. */
export async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.help}\n  ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join("\n  ")}`);
  expect(summary, summary.join("\n")).toEqual([]);
}
