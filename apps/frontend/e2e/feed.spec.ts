import { expect, test } from "@playwright/test";
import { check, seedWatch, setFixtureVersion, signUp } from "./helpers";

test.afterAll(() => setFixtureVersion("v1"));

test("feed shows confirmed changes, filters them, and keeps fetch failures in health", async ({ page }) => {
  await setFixtureVersion("v1");
  const s = await signUp(page);
  const { orgId, watchId, url } = await seedWatch(page, s);
  await check(page, s, orgId, watchId); // baseline
  await setFixtureVersion("v2");
  await check(page, s, orgId, watchId); // candidate
  await check(page, s, orgId, watchId); // confirmed on the second consecutive check

  await page.goto(`/orgs/${orgId}/feed`);
  const events = page.getByTestId("event-list").getByRole("listitem");
  await expect(events.first()).toBeVisible();
  const total = await events.count();
  await expect(events.filter({ hasText: "Price increase" }).first()).toBeVisible();

  // Type filter (kept in the URL so it can be shared). More filters sit behind a toggle.
  await page.getByRole("button", { name: /^Filters/ }).click();
  await page.getByRole("checkbox", { name: "Price decrease" }).check();
  await expect(page).toHaveURL(/type=price_decrease/);
  const decreases = await page.getByTestId("event-list").count();
  if (decreases === 0) await expect(page.getByText("No events match these filters")).toBeVisible();
  await page.getByRole("checkbox", { name: "Price decrease" }).uncheck();
  await page.getByRole("checkbox", { name: "Price increase" }).check();
  await expect(events.filter({ hasNotText: "Price increase" })).toHaveCount(0);
  await expect(events.first()).toContainText("Price increase");

  // Confidence and date filters.
  await page.getByLabel("Minimum confidence").selectOption("0.9");
  await expect(page).toHaveURL(/confidence=0.9/);
  await page.getByLabel("From", { exact: true }).fill("2000-01-01");
  await page.getByLabel("To", { exact: true }).fill("2000-01-02");
  await expect(page.getByText("No events match these filters")).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(events).toHaveCount(total);

  // Detail: before/after, evidence URL, observation time, confidence.
  await events.filter({ hasText: "Price increase" }).first().getByRole("link").first().click();
  await expect(page.getByRole("heading", { name: "Previous observation" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Confirmed observation" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Evidence URL/ })).toHaveAttribute("href", url);
  await expect(page.getByText(/% (high|medium|low) confidence/).first()).toBeVisible();
  await page.getByText("View captured values").click();
  await expect(page.getByRole("heading", { name: "Before" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "After" })).toBeVisible();
  await expect(page.getByText("Observed").first()).toBeVisible();

  // Save it, and find it under Saved.
  await page.getByRole("button", { name: /^Save/ }).click();
  await page.goto(`/orgs/${orgId}/saved`);
  await expect(page.getByRole("list", { name: "Saved changes" }).getByRole("listitem")).toHaveCount(1);

  // The weekly brief is built from the same confirmed events.
  await page.goto(`/orgs/${orgId}/brief`);
  await expect(page.getByTestId("brief-headline")).toContainText("confirmed change");

});

test("fetch failures are health status, not competitor events", async ({ page }) => {
  const s = await signUp(page);
  const { orgId, watchId } = await seedWatch(page, s, "/blocked/pricing");
  await check(page, s, orgId, watchId);
  await page.goto(`/orgs/${orgId}/feed`);
  await expect(page.getByText("No competitor changes yet")).toBeVisible();
  const health = page.getByTestId("health-list");
  await expect(health.locator('[data-state="blocked"]')).toHaveText("Blocked");
});
