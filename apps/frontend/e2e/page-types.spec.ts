import { expect, test } from "@playwright/test";
import { api, check, expectAccessible, fixtureUrl, setFixtureVersion, signUp } from "./helpers";

test.afterAll(() => setFixtureVersion("v1"));

test("release notes and product pages report readable changes", async ({ page }) => {
  await setFixtureVersion("v1");
  const s = await signUp(page);
  const org = await api(page, s, "POST", "/v1/orgs", { name: "Release team" });
  await api(page, s, "POST", `/v1/orgs/${org.id}/competitors`, { name: "Acme" });

  await page.goto(`/orgs/${org.id}/setup`);
  await page.getByLabel("Competitor", { exact: true }).selectOption({ label: "Acme" });
  await page.getByRole("button", { name: "Enter page addresses instead" }).click();
  await page.getByLabel("Public URL").fill(fixtureUrl("/acme/changelog"));
  await page.getByLabel("Page type").selectOption({ label: "Release notes" });
  await page.getByRole("button", { name: "Another page" }).click();
  await page.getByLabel("Public URL").nth(1).fill(fixtureUrl("/acme/product"));
  await page.getByLabel("Page type").nth(1).selectOption({ label: "Product page" });
  await page.getByRole("button", { name: "Check and add pages" }).click();
  await expect(page.getByRole("form", { name: "Pages to monitor" }).getByRole("status").filter({ hasText: "Added" })).toHaveCount(2);

  const watches = await (await page.request.get(`/v1/orgs/${org.id}/watches`)).json();
  const checkAll = async () => { for (const w of watches) await check(page, s, org.id, w.id); };
  await checkAll(); // baseline
  await setFixtureVersion("v2");
  await checkAll(); // candidate
  await checkAll(); // confirmed

  await page.goto(`/orgs/${org.id}/watchlist`);
  await expect(page.getByTestId("watch-row").filter({ hasText: "Release notes" })).toHaveCount(1);

  await page.goto(`/orgs/${org.id}/feed`);
  const events = page.getByTestId("event-list").getByRole("listitem");
  await expect(events).toHaveCount(2);
  await expect(events.filter({ hasText: "Released: Single sign-on for every plan" })).toHaveCount(1);
  await events.filter({ hasText: "Updated: Alerts" }).getByRole("link").first().click();
  await expect(page.getByText("Get an email when a metric moves.").first()).toBeVisible();
  await expect(page.getByText("Get a chat message or an email when a metric moves.").first()).toBeVisible();
  await expectAccessible(page);
});

test("each member chooses whether to get the weekly brief by email", async ({ page }) => {
  const s = await signUp(page);
  const org = await api(page, s, "POST", "/v1/orgs", { name: "Brief team" });
  await page.goto(`/orgs/${org.id}/settings`);
  const box = page.getByRole("checkbox", { name: /Email me the weekly brief/ });
  await expect(box).toBeChecked();
  await expect(page.getByText("Verify your email address to receive it.")).toBeVisible();
  await box.click();
  await expect(page.getByText("You won't get the brief by email.")).toBeVisible();
  await page.reload();
  await expect(box).not.toBeChecked();
  await expectAccessible(page);
});
