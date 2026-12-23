import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { WEB_URL } from "./env";
import { api, devSupport, expectAccessible, PASSWORD, seedWatch, signInWithForm, signUp } from "./helpers";

const NEW_PASSWORD = "a brand new passphrase 42";

test("reset a forgotten password from the emailed link", async ({ page, context }) => {
  const { email } = await signUp(page);
  await context.clearCookies();
  await page.goto("/login");
  await page.getByRole("link", { name: /forgot/i }).click();
  await expect(page).toHaveURL(/\/forgot-password$/); // sign-in has an email field too
  await page.getByLabel("Email address").fill(email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText("Check your email")).toBeVisible();

  const link = devSupport("reset-link", email, "--web", WEB_URL);
  await page.goto(link);
  await page.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await page.getByLabel("Repeat new password").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Set new password" }).click();
  await expect(page).toHaveURL(/\/login/);
  await signInWithForm(page, email, NEW_PASSWORD);
  await expect(page).toHaveURL(/\/onboarding/);

  await page.goto(link); // works once
  await page.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await page.getByLabel("Repeat new password").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Set new password" }).click();
  await expect(page.getByRole("link", { name: "Get a new link" })).toBeVisible();
});

test("download personal data, then delete the account and its workspace", async ({ page }) => {
  const s = await signUp(page);
  const { orgId } = await seedWatch(page, s);
  await page.goto(`/orgs/${orgId}/settings`);
  await expect(page.getByRole("button", { name: "Notifications", exact: true })).toBeVisible();

  const [download] = await Promise.all([
    page.waitForEvent("download"), page.getByRole("button", { name: "Download my data" }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("compeior-account-export.json");
  const data = JSON.parse(await readFile(await download.path(), "utf8"));
  expect(data.profile.email).toBe(s.email);
  expect(data.memberships[0].org_id).toBe(orgId);
  expect(data).toMatchObject({ saved_changes: [], notifications: [], support_messages: [], invitations: [] });

  await page.getByRole("button", { name: "Delete my account" }).click();
  const dialog = page.getByRole("dialog");
  const confirm = dialog.getByRole("button", { name: "Delete account" });
  await expect(confirm).toBeDisabled();
  await dialog.getByLabel(`Type ${s.email} to confirm`).fill(s.email);
  await dialog.getByLabel("Password").fill(PASSWORD);
  await expectAccessible(page);
  await confirm.click();
  await expect(page).toHaveURL(/\/\?account=deleted/);

  await page.goto("/login");
  await signInWithForm(page, s.email);
  await expect(page.getByRole("alert").filter({ hasText: "Email or password is incorrect" })).toBeVisible();
});

test("an owner deletes a workspace after typing its name", async ({ page }) => {
  const s = await signUp(page);
  const org = await api(page, s, "POST", "/v1/orgs", { name: "Short Lived" });
  await page.goto(`/orgs/${org.id}/settings`);
  await page.getByRole("button", { name: "Delete Short Lived" }).click();
  await page.getByLabel("Type Short Lived to confirm").fill("Short Lived");
  await page.getByRole("button", { name: "Delete workspace" }).click();
  await expect(page).toHaveURL(/\/onboarding/);
});
