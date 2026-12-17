import { expect, test } from "@playwright/test";
import { api, check, devSupport, expectAccessible, seedWatch, setFixtureVersion, signUp } from "./helpers";

test.describe.configure({ mode: "serial" });

test("signed-out screens are accessible", async ({ page }) => {
  for (const path of ["/login", "/register", "/verify-email", "/invites/accept"]) {
    await page.goto(path);
    await expect(page.locator("main")).toBeVisible();
    await expectAccessible(page);
  }
});

for (const scheme of ["light", "dark"] as const) {
  test(`workspace screens are accessible (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await setFixtureVersion("v1");
    const s = await signUp(page);
    await page.goto("/onboarding");
    await expect(page.getByLabel("Workspace name")).toBeVisible();
    await expectAccessible(page);

    const { orgId, watchId } = await seedWatch(page, s);
    await check(page, s, orgId, watchId);
    await setFixtureVersion("v2");
    await check(page, s, orgId, watchId);
    await check(page, s, orgId, watchId);
    await setFixtureVersion("v1");
    await api(page, s, "POST", `/v1/orgs/${orgId}/invites`, { email: `a11y-${Date.now()}@example.com`, role: "analyst" });

    const screens: [string, string][] = [
      ["watchlist", "Watchlist"], ["feed", "Intelligence feed"], ["usage", "Usage & billing"],
      ["team", "Team"], ["setup", "Add competitor or pages"],
    ];
    for (const [path, heading] of screens) {
      await page.goto(`/orgs/${orgId}/${path}`);
      await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
      await expect(page.getByRole("status", { name: /Loading/ })).toHaveCount(0);
      await expectAccessible(page);
    }
    await page.goto(`/orgs/${orgId}/feed`);
    await page.getByRole("link", { name: /Evidence and comparison/ }).first().click();
    await expect(page.getByRole("heading", { name: "Before" })).toBeVisible();
    await expectAccessible(page);

    await page.goto(`/orgs/${orgId}/usage`);
    await page.getByRole("button", { name: "Preview usage" }).click();
    await expect(page.getByTestId("usage-preview")).toBeVisible();
    await expectAccessible(page);

    devSupport("make-staff", s.email);
    await page.goto("/admin");
    await expect(page.getByRole("heading", { name: "Operator cost console" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Cost by source" })).toBeVisible();
    await expectAccessible(page);
  });
}

test("the admin console is staff-only", async ({ page }) => {
  await signUp(page);
  await page.goto("/admin");
  await expect(page.getByText("Operators only")).toBeVisible();
  await expectAccessible(page);
});
