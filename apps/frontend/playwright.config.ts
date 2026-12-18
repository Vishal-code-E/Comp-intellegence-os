import { defineConfig, devices } from "@playwright/test";
import { API_PORT, API_URL, apiEnv, BACKEND, FIXTURE_PORT, FIXTURES, PYTHON, WEB_PORT, WEB_URL } from "./e2e/env";

// Set PW_CHROMIUM_PATH to reuse an already installed Chromium.
const launchOptions = process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {};

export default defineConfig({
  testDir: "./e2e",
  // Public-page specs run under playwright.public.config.ts (no API needed).
  testIgnore: "public/**",
  // One worker: tests share the fixture server's switchable state.
  workers: 1,
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: WEB_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      name: "fixtures",
      command: `"${PYTHON}" -m comi_worker.fixture_server --host 127.0.0.1 --port ${FIXTURE_PORT}`,
      cwd: BACKEND,
      url: `${FIXTURES}/robots.txt`,
      reuseExistingServer: false,
    },
    {
      name: "api",
      command: "./e2e/start-api.sh",
      env: { ...apiEnv(), E2E_API_PORT: String(API_PORT), E2E_PYTHON: PYTHON },
      url: `${API_URL}/v1/health`,
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      name: "web",
      command: `npx next build && npx next start -p ${WEB_PORT}`,
      env: { NEXT_DIST_DIR: ".next-e2e", COMI_API_URL: API_URL, NEXT_TELEMETRY_DISABLED: "1" },
      url: `${WEB_URL}/login`,
      timeout: 300_000,
      reuseExistingServer: false,
    },
  ],
});
