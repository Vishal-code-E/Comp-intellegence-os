import { defineConfig, devices } from "@playwright/test";

/**
 * Public pages only (home, contact, sign-in screens): no API, database or
 * fixture server needed. Runs a production build at three widths.
 *   npm run e2e:public
 * Set PW_CHROMIUM_PATH to reuse an already installed Chromium.
 */
const PORT = Number(process.env.E2E_PUBLIC_PORT ?? 3200);
const launchOptions = process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {};

export default defineConfig({
  testDir: "./e2e/public",
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: `http://localhost:${PORT}`, trace: "retain-on-failure", screenshot: "only-on-failure", launchOptions },
  projects: [
    { name: "mobile-390", use: { ...devices["Desktop Chrome"], viewport: { width: 390, height: 844 }, hasTouch: true } },
    { name: "tablet-768", use: { ...devices["Desktop Chrome"], viewport: { width: 768, height: 1024 } } },
    { name: "desktop-1366", use: { ...devices["Desktop Chrome"], viewport: { width: 1366, height: 900 } } },
  ],
  webServer: {
    command: `npx next build && npx next start -p ${PORT}`,
    env: { NEXT_DIST_DIR: ".next-e2e", NEXT_TELEMETRY_DISABLED: "1" },
    url: `http://localhost:${PORT}/`,
    timeout: 300_000,
    reuseExistingServer: !process.env.CI,
  },
});
