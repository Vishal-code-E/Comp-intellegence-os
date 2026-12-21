import { expect, test } from "@playwright/test";
import { api, devSupport, fixtureUrl, setFixtureVersion, signUp } from "./helpers";

test.beforeAll(() => setFixtureVersion("v1"));

test("analyze pasted text, a link and a name; track the link", async ({ page }) => {
  const s = await signUp(page);
  const org = await api(page, s, "POST", "/v1/orgs", { name: "Analyze team" });

  // The workspace opens on the Assistant (route: analyze).
  await page.goto(`/orgs/${org.id}`);
  await expect(page).toHaveURL(new RegExp(`/orgs/${org.id}/analyze$`));
  await expect(page.getByRole("heading", { level: 1, name: /How can I help/ })).toBeVisible();
  const box = page.getByLabel("Pricing link, competitor name or pricing text");

  // 1. Pasted text (the sample): plans and highlights, nothing to track.
  await page.getByRole("button", { name: /Try a sample/ }).click();
  await expect(page.getByRole("heading", { name: "Pricing from your paste" })).toBeFocused();
  await expect(page.getByTestId("analysis-plans").getByRole("listitem")).toHaveCount(4);
  const highlights = page.getByTestId("analysis-highlights");
  await expect(highlights).toContainText("Has a free plan");
  await expect(highlights).toContainText("Cheapest paid plan: Team at $12 per user / month");
  await expect(highlights).toContainText("Free trial: 14 days");
  await expect(page.getByText("Pasted pricing can't be tracked.")).toBeVisible();

  // 2. A name that matches no website asks for a link instead (keyboard: Enter submits).
  await box.fill("zq9x unlikely name");
  await box.press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "We couldn't find a website for that name" })).toBeVisible();

  // 3. A link: plans, then track it as a new competitor.
  const url = fixtureUrl("/acme/pricing");
  await box.fill(url);
  await box.press("Enter");
  // The chat keeps earlier answers above, so read the newest one.
  await expect(page.getByTestId("analysis-plans").last().getByRole("listitem")).toHaveCount(4);
  await page.getByLabel("Competitor name", { exact: true }).last().fill("Acme");
  await page.getByRole("button", { name: "Track price changes" }).last().click();
  await expect(page.getByText("Tracking started")).toBeVisible();
  const watches = await (await page.request.get(`/v1/orgs/${org.id}/watches`)).json();
  expect(watches.map((w: { url: string }) => w.url)).toEqual([url]);

  // Analyzing it again reuses the competitor and says it's already tracked.
  await box.fill(url);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("We'll check this page on your plan's schedule and add it to Acme.")).toBeVisible();
  await page.getByRole("button", { name: "Track price changes" }).last().click();
  await expect(page.getByText("You already monitor this page")).toBeVisible();
});

test("a robots-disallowed link says why and offers pasting instead", async ({ page }) => {
  const s = await signUp(page);
  const org = await api(page, s, "POST", "/v1/orgs", { name: "Robots team" });
  await page.goto(`/orgs/${org.id}/analyze`);
  const box = page.getByLabel("Pricing link, competitor name or pricing text");
  await box.fill(fixtureUrl("/private/pricing"));
  await box.press("Enter");
  await expect(page.getByText("This site doesn't allow automated reading")).toBeVisible();
  await page.getByRole("button", { name: "Paste the text instead" }).click();
  await expect(box).toBeFocused();
});

test("a viewer can analyze but not track", async ({ page, browser }) => {
  const owner = await signUp(page);
  const org = await api(page, owner, "POST", "/v1/orgs", { name: "Viewer team" });
  devSupport("set-limit", org.id, "seats", "5"); // Starter has one seat
  const viewerEmail = `viewer-${Date.now()}@example.com`;
  await api(page, owner, "POST", `/v1/orgs/${org.id}/invites`, { email: viewerEmail, role: "viewer" });
  const ctx = await browser.newContext();
  const viewerPage = await ctx.newPage();
  const viewer = await signUp(viewerPage, viewerEmail);
  await api(viewerPage, viewer, "POST", "/v1/auth/verify-email", { token: devSupport("verify-link", viewerEmail, "--token-only") });
  await api(viewerPage, viewer, "POST", "/v1/invites/accept", { token: devSupport("invite-link", viewerEmail, "--token-only") });
  await viewerPage.goto(`/orgs/${org.id}/analyze`);
  const box = viewerPage.getByLabel("Pricing link, competitor name or pricing text");
  await box.fill(fixtureUrl("/acme/pricing"));
  await box.press("Enter");
  await expect(viewerPage.getByTestId("analysis-plans").getByRole("listitem")).toHaveCount(4);
  await expect(viewerPage.getByRole("button", { name: "Track price changes" })).toHaveCount(0);
  await expect(viewerPage.getByText(/To track this page, ask an Owner, Admin or Analyst/)).toBeVisible();
  await ctx.close();
});
