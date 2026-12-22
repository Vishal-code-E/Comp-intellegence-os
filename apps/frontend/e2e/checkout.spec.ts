import { expect, test } from "@playwright/test";
import { api, expectAccessible, signUp, uid } from "./helpers";

/** Stripe is stubbed at the edges: what our API would return, and Stripe's own
 * page. Everything between is the real app. */
test("review an order, retry a failure safely, pay on Stripe and come back", async ({ page }) => {
  const s = await signUp(page);
  const org = await api(page, s, "POST", "/v1/orgs", { name: `Pay ${uid()}` });
  const sent: { key: string; body: unknown }[] = [];
  await page.route("**/v1/orgs/*/billing/checkout", async (route) => {
    sent.push({ key: route.request().headers()["idempotency-key"], body: route.request().postDataJSON() });
    if (sent.length === 1) {
      return route.fulfill({ status: 503, json: { code: "billing_provider_unavailable", message: "x", request_id: "rid-e2e" } });
    }
    return route.fulfill({ status: 202, json: { status: "redirect", checkout_url: "https://checkout.stripe.com/c/pay/cs_test_e2e" } });
  });
  await page.route("https://checkout.stripe.com/**", (route) =>
    route.fulfill({ contentType: "text/html", body: "<h1>Stripe Checkout</h1>" }));

  await page.goto(`/orgs/${org.id}/billing`);
  await page.getByRole("link", { name: "Subscribe to Starter" }).click();
  await expect(page.getByRole("heading", { name: "Checkout" })).toBeVisible();
  await page.getByRole("radio", { name: /Growth/ }).check();
  await page.getByRole("button", { name: "Add one Extra seat" }).click();
  await expect(page.getByTestId("order-total")).toHaveText("$52.00");
  await expectAccessible(page);

  const pay = page.getByRole("button", { name: "Continue to payment" });
  await pay.click();
  await expect(page.getByRole("alert").filter({ hasText: "Stripe can't be reached" })).toContainText("rid-e2e");
  await pay.click();
  await expect(page.getByRole("heading", { name: "Stripe Checkout" })).toBeVisible();
  expect(sent[1]).toEqual(sent[0]); // same purchase, same key
  expect(sent[0].body).toEqual({ plan_code: "growth", addons: { extra_seat: 1 } });
});

test("typing the success address by hand grants nothing", async ({ page }) => {
  const s = await signUp(page);
  const org = await api(page, s, "POST", "/v1/orgs", { name: `Free ${uid()}` });
  await page.goto(`/orgs/${org.id}/billing?billing=success`);
  await expect(page.getByText("No payment was made")).toBeVisible(); // the real API's answer
  await expect(page.getByTestId("subscription-status")).toHaveText("Trial");
  await expectAccessible(page);
});

test("the app cannot be framed", async ({ page }) => {
  const r = await page.goto("/login");
  expect(r!.headers()["content-security-policy"]).toContain("frame-ancestors 'none'");
});

for (const scheme of ["light", "dark"] as const) {
  test(`checkout on a phone (${scheme})`, async ({ page }, info) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.setViewportSize({ width: 390, height: 844 });
    const s = await signUp(page);
    const org = await api(page, s, "POST", "/v1/orgs", { name: `Phone ${uid()}` });
    await page.goto(`/orgs/${org.id}/billing/checkout?plan=growth&addon=extra_seat`);
    await expect(page.getByTestId("order-total")).toHaveText("$52.00");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    await expectAccessible(page);
    await page.screenshot({ path: info.outputPath(`checkout-phone-${scheme}.png`), fullPage: true });
    await page.setViewportSize({ width: 1366, height: 900 });
    await page.screenshot({ path: info.outputPath(`checkout-desktop-${scheme}.png`), fullPage: true });
  });
}
