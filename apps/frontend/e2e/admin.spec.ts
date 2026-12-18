import { expect, test } from "@playwright/test";
import { check, devSupport, seedWatch, setFixtureVersion, signUp } from "./helpers";

test("staff pause a source from the cost console and customers see it paused", async ({ page }) => {
  await setFixtureVersion("v1");
  const s = await signUp(page);
  const { orgId, watchId, url } = await seedWatch(page, s);
  await check(page, s, orgId, watchId);
  devSupport("make-staff", s.email);

  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Queue health" })).toBeVisible();
  const row = page.getByTestId("source-row").filter({ hasText: url });
  await row.getByRole("button", { name: `Pause ${url}` }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Reason").fill("site asked us to slow down");
  await dialog.getByRole("button", { name: "Pause source" }).click();
  await expect(row).toContainText("paused");
  await expect(row).toContainText("paused by operator: site asked us to slow down");

  await page.goto(`/orgs/${orgId}/watchlist`);
  const watch = page.getByTestId("watch-row");
  await expect(watch.locator("[data-state]")).toHaveText("Paused");
  await expect(watch.getByRole("button", { name: `Resume ${url}` })).toBeDisabled();

  await page.goto("/admin");
  await row.getByRole("button", { name: `Resume ${url}` }).click();
  await page.getByRole("dialog").getByLabel("Reason").fill("site confirmed the new rate");
  await page.getByRole("dialog").getByRole("button", { name: "Resume source" }).click();
  await expect(row).toContainText("approved");
});
