import { expect, test } from "@playwright/test";
import { api, check, devSupport, fixtureUrl, seedWatch, setFixtureVersion, signUp } from "./helpers";

test.beforeAll(() => setFixtureVersion("v1"));

test("add a watch, check it, pause, resume and archive", async ({ page }) => {
  const s = await signUp(page);
  const org = await api(page, s, "POST", "/v1/orgs", { name: "Watch team" });
  await api(page, s, "POST", `/v1/orgs/${org.id}/competitors`, { name: "Acme" });

  await page.goto(`/orgs/${org.id}/setup`);
  await page.getByLabel("Competitor", { exact: true }).selectOption({ label: "Acme" });
  const url = fixtureUrl("/acme/pricing");
  await page.getByRole("button", { name: "Enter page addresses instead" }).click();
  await page.getByLabel("Public URL").fill(url);
  await page.getByRole("button", { name: "Check and add pages" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Added" })).toBeVisible();

  await page.getByRole("link", { name: "Watchlist", exact: true }).click();
  const row = page.getByTestId("watch-row");
  await expect(row.locator("[data-state]")).toHaveText("Baseline pending");
  await expect(row).toContainText("No successful check yet");
  await expect(row).toContainText("Every day");

  const checkNow = row.getByRole("button", { name: new RegExp(`^Check now\\s+for ${url.replace(/[?.]/g, "\\$&")}\\s+\\(\\d+ left\\)$`) });
  await expect(checkNow).toContainText("left)");
  await checkNow.click();
  await expect(page.getByText(/Check (completed|queued)/)).toBeVisible();
  await expect(row.locator("[data-state]")).toHaveText("Active");
  await expect(row).not.toContainText("No successful check yet");

  await row.getByRole("button", { name: `Pause ${url}` }).click();
  await expect(row.locator("[data-state]")).toHaveText("Paused");
  await expect(row).toContainText("Not scheduled");
  await row.getByRole("button", { name: `Resume ${url}` }).click();
  await expect(row.locator("[data-state]")).toHaveText("Active");

  await row.getByRole("button", { name: `Archive ${url}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Archive" }).click();
  await expect(page.getByText("No pages monitored yet")).toBeVisible();
});

test("a blocked source shows why, with no bypass and no check", async ({ page }) => {
  const s = await signUp(page);
  const { orgId, watchId, url } = await seedWatch(page, s, "/blocked/pricing");
  await check(page, s, orgId, watchId); // the site answers with a CAPTCHA: collection stops

  await page.goto(`/orgs/${orgId}/watchlist`);
  const row = page.getByTestId("watch-row");
  await expect(row.locator("[data-state]")).toHaveText("Blocked");
  await expect(row.getByTestId("state-reason")).toContainText("There is no override.");
  await expect(row.getByRole("button", { name: /^Check now/ })).toBeDisabled();
  await expect(row.getByRole("button", { name: `Pause ${url}` })).toHaveCount(0);
  await expect(row.getByRole("button", { name: /resume|retry|bypass/i })).toHaveCount(0);
});

test("role-gated actions: a viewer sees but can't use them", async ({ browser, page }) => {
  const owner = await signUp(page);
  const { orgId } = await seedWatch(page, owner);
  devSupport("set-limit", orgId, "seats", "5"); // Starter has one seat
  const viewerEmail = `viewer-${Date.now()}@example.com`;
  await api(page, owner, "POST", `/v1/orgs/${orgId}/invites`, { email: viewerEmail, role: "viewer" });

  const ctx = await browser.newContext();
  const vpage = await ctx.newPage();
  const viewer = await signUp(vpage, viewerEmail);
  await api(vpage, viewer, "POST", "/v1/auth/verify-email", { token: devSupport("verify-link", viewerEmail, "--token-only") });
  await api(vpage, viewer, "POST", "/v1/invites/accept", { token: devSupport("invite-link", viewerEmail, "--token-only") });

  await vpage.goto(`/orgs/${orgId}/watchlist`);
  await expect(vpage.getByTestId("role-badge")).toContainText("Viewer");
  const checkNow = vpage.getByTestId("watch-row").getByRole("button", { name: /^Check now/ });
  await expect(checkNow).toBeDisabled();
  await expect(checkNow).toHaveAttribute("data-gated", "role");
  await expect(checkNow).toHaveAccessibleDescription("Requires the Owner, Admin or Analyst role.");

  await vpage.goto(`/orgs/${orgId}/team`);
  await expect(vpage.getByText("Inviting requires the Owner or Admin role.")).toBeVisible();
  await expect(vpage.getByRole("button", { name: "Invite", exact: true })).toHaveCount(0);
  await expect(vpage.getByRole("link", { name: "Audit log" })).toHaveCount(0);
  await expect(vpage.getByRole("heading", { name: "Pending invites" })).toHaveCount(0);
  await ctx.close();
});
