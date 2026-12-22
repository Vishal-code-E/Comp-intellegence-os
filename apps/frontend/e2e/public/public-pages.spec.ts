import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

/** Public Compeior pages: home, contact and the sign-in screens. These
 * render without the API; anything that needs data is covered by the
 * full-stack specs in ../ (npm run e2e). */

async function expectAccessible(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.help}\n  ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join("\n  ")}`);
  expect(summary, summary.join("\n")).toEqual([]);
}

async function expectNoHorizontalScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

const isMobile = (page: Page) => (page.viewportSize()?.width ?? 1366) < 721;

test("home: hero, product illustration, how it works, pricing and FAQ", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: /Stay ahead of every\s*competitor move\./ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Start free trial" }).first()).toHaveAttribute("href", "/register");
  await expect(page.getByRole("figure").first()).toContainText("Illustration of the compeior change feed");
  await expect(page.getByRole("heading", { name: /From a website to\s*verified changes\./ })).toBeVisible();
  await expect(page.getByRole("link", { name: "Start with Growth" })).toHaveAttribute("href", "/register?plan=growth");
  await page.getByText("Do you bypass robots.txt or blocking?").click();
  await expect(page.getByText("There is no override.")).toBeVisible();
  await expectNoHorizontalScroll(page);
  await expectAccessible(page);
});

test("home: skip link and use-case tabs work from the keyboard", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  const first = page.getByRole("tab", { name: /Founders/ });
  await first.focus();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("tab", { name: /Product teams/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tabpanel")).toContainText("Packaging change");
});

test("main navigation works at this width", async ({ page }) => {
  await page.goto("/");
  if (isMobile(page)) {
    const toggle = page.getByRole("button", { name: "Navigation menu" });
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Escape");
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await toggle.click();
  }
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Contact" }).click();
  await expect(page).toHaveURL(/\/contact$/);
  await expect(page.getByRole("heading", { level: 1, name: /Let.s talk about\s*your market\./ })).toBeVisible();
});

test("contact: fields are labelled and a short message is rejected before sending", async ({ page }) => {
  await page.goto("/contact");
  await page.getByLabel("Name").fill("Alex Morgan");
  await page.getByLabel("Work email").fill("alex@example.com");
  await page.getByLabel("What can we help with?").selectOption({ label: "Billing" });
  await page.getByLabel("Message").fill("Hi");
  await expect(page.getByText("Write at least 10 characters.")).toBeVisible();
  await expectNoHorizontalScroll(page);
  await expectAccessible(page);
});

test("legal pages are linked, readable and marked as drafts without company details", async ({ page }) => {
  await page.goto("/contact");
  for (const [link, heading] of [["Terms", "Terms of Service"], ["Privacy", "Privacy Policy"], ["Refunds", "Refund and Cancellation Policy"]]) {
    await page.getByRole("navigation", { name: "Legal" }).getByRole("link", { name: link }).click();
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await expect(page.getByText("Draft, not in force.")).toBeVisible();
    await expectNoHorizontalScroll(page);
    await expectAccessible(page);
  }
});

test("register carries the chosen plan; sign in links back", async ({ page }) => {
  await page.goto("/register?plan=growth");
  await expect(page.getByRole("heading", { level: 1, name: "Create your account" })).toBeVisible();
  await expect(page.getByText(/Switch to Growth under Billing/)).toBeVisible();
  await page.getByLabel("Password").fill("short");
  await expect(page.getByText("Use at least 12 characters.")).toBeVisible();
  await page.getByRole("link", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Welcome back" })).toBeVisible();
  await expectNoHorizontalScroll(page);
  await expectAccessible(page);
});

test("the signed-in app stays behind the session gate", async ({ page }) => {
  await page.goto("/app");
  await expect(page).toHaveURL(/\/login\?next=%2Fapp/);
});
