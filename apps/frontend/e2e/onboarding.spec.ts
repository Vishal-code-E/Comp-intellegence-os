import { expect, test } from "@playwright/test";
import { fixtureUrl, signUp } from "./helpers";

test("onboarding: workspace, competitor, approved pages and plain policy failures", async ({ page }) => {
  await signUp(page);
  await page.goto("/onboarding");

  await page.getByLabel("Workspace name").fill("Pricing team");
  await page.getByRole("button", { name: "Create workspace" }).click();

  // Discovery is offered first; entering addresses is the fallback.
  await expect(page.getByRole("heading", { name: "Find pages to monitor" })).toBeVisible();
  await page.getByRole("button", { name: "Enter page addresses instead" }).click();
  await page.getByLabel("Competitor name").fill("Acme Analytics");
  await page.getByRole("button", { name: "Add competitor" }).click();
  await expect(page.getByLabel("Public URL")).toBeVisible();

  // Coverage limitations are shown before any page is chosen.
  await expect(page.getByText("What we can monitor today")).toBeVisible();
  await expect(page.getByRole("option", { name: /Product page \(not extracted yet\)/ })).toBeDisabled();

  const url = page.getByLabel("Public URL");
  const submit = page.getByRole("button", { name: "Check and add pages" });

  // Robots.txt disallows /private/: explained, never bypassed.
  await url.fill(fixtureUrl("/private/pricing"));
  await submit.click();
  await expect(page.getByRole("alert").filter({ hasText: "robots.txt" })).toBeVisible();

  // An unsafe scheme gets a plain explanation too.
  await url.fill("ftp://example.com/pricing");
  await submit.click();
  await expect(page.getByRole("alert").filter({ hasText: /http/i })).toBeVisible();

  await url.fill(fixtureUrl("/acme/pricing"));
  await submit.click();
  const added = page.getByRole("status").filter({ hasText: "Added" });
  await expect(added).toBeVisible();
  await expect(added.locator('[data-state="baseline_pending"]')).toHaveText("Baseline pending");

  await page.getByRole("link", { name: "Go to watchlist" }).click();
  await expect(page.getByRole("heading", { name: "Watchlist" })).toBeVisible();
  await expect(page.getByTestId("role-badge")).toContainText("Owner");
  await expect(page.getByTestId("watch-row")).toHaveCount(1);
});
