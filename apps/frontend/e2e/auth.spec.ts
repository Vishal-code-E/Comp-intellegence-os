import { expect, test } from "@playwright/test";
import { WEB_URL } from "./env";
import { PASSWORD, signInWithForm, signUp, uid } from "./helpers";

test("protected routes send signed-out visitors to sign in and back", async ({ page }) => {
  await page.goto("/orgs/00000000-0000-0000-0000-000000000000/watchlist");
  await expect(page).toHaveURL(/\/login\?next=%2Forgs%2F/);
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
});

test("sign in with email and password, then sign out", async ({ page, context }) => {
  const { email } = await signUp(page);
  await context.clearCookies();

  await page.goto("/login");
  // Only providers configured on the API are offered; the e2e API has none.
  await expect(page.getByRole("link", { name: /sign-in$/ })).toHaveCount(0);

  await signInWithForm(page, email, "wrong password 123");
  await expect(page.getByRole("alert").filter({ hasText: "Email or password is incorrect" })).toBeVisible();
  await expect(page).toHaveURL(/\/login/);

  await signInWithForm(page, email);
  // No workspace yet: the app starts onboarding.
  await expect(page).toHaveURL(/\/onboarding/);
  await expect(page.getByRole("heading", { name: "Set up competitor monitoring" })).toBeVisible();

  await page.getByRole("button", { name: `Account menu for ${email}` }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/app");
  await expect(page).toHaveURL(/\/login/);
});

test("an expired session returns to sign in with an explanation", async ({ page, context }) => {
  await signUp(page);
  await context.addCookies([{ name: "comi_session", value: "expired-or-revoked", url: WEB_URL }]);
  await page.goto("/onboarding");
  await expect(page).toHaveURL(/\/login\?expired=1&next=%2Fonboarding/);
  await expect(page.getByText("Your session ended")).toBeVisible();
});

test("register creates an account and starts onboarding", async ({ page }) => {
  const email = `e2e-${uid()}@example.com`;
  await page.goto("/register");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill("short");
  await expect(page.getByText("Use at least 12 characters.")).toBeVisible();
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/onboarding/);
});
