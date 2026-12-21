import { expect, test } from "@playwright/test";
import { check, devSupport, seedWatch, setFixtureVersion, signUp } from "./helpers";

test.beforeAll(() => setFixtureVersion("v1"));

test("quota exhausted: checks pause, reads stay available, alerts show", async ({ page }) => {
  const s = await signUp(page);
  const { orgId, watchId } = await seedWatch(page, s);
  devSupport("set-limit", orgId, "checks_per_cycle", "1");
  await check(page, s, orgId, watchId); // uses the only check

  await page.goto(`/orgs/${orgId}/watchlist`);
  await expect(page.getByRole("alert").filter({ hasText: "Quota exhausted" })).toBeVisible();
  const checkNow = page.getByTestId("watch-row").getByRole("button", { name: /^Check now\s+for .*\s\(0 left\)$/ });
  await expect(checkNow).toBeDisabled();
  await expect(checkNow).toHaveAccessibleDescription("No checks left this cycle.");
  await expect(page.getByTestId("watch-row")).toContainText("After reset");

  // The API is the source of truth: it refuses too, with a request ID.
  const r = await page.request.post(`/v1/orgs/${orgId}/watches/${watchId}/checks`, { headers: { "X-CSRF-Token": s.csrf } });
  expect(r.status()).toBe(409);
  const body = await r.json();
  expect(body.code).toBe("quota_exhausted");
  expect(body.request_id).toBeTruthy();

  // Usage lives under Settings: open it, then its Usage tab.
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("navigation", { name: "Settings" }).getByRole("link", { name: "Usage", exact: true }).click();
  await expect(page.getByTestId("checks-remaining")).toHaveText("0");
  await expect(page.getByRole("alert").filter({ hasText: "Quota exhausted" })).toBeVisible();
  // Feed and evidence stay readable.
  await page.getByRole("link", { name: "Change feed", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Change feed" })).toBeVisible();
  await expect(page.getByText(/No competitor changes yet|Price/).first()).toBeVisible();
});

test("usage alerts at 70 and 90 percent", async ({ page }) => {
  const s = await signUp(page);
  const { orgId, watchId } = await seedWatch(page, s);
  devSupport("set-limit", orgId, "checks_per_cycle", "10");
  for (let i = 0; i < 7; i++) await check(page, s, orgId, watchId);
  await page.goto(`/orgs/${orgId}/usage`);
  await expect(page.getByText("70% of this cycle's checks used")).toBeVisible();
  for (let i = 0; i < 2; i++) await check(page, s, orgId, watchId);
  await page.reload();
  await expect(page.getByText("90% of this cycle's checks used")).toBeVisible();
  await expect(page.getByTestId("checks-remaining")).toHaveText("1");
});
