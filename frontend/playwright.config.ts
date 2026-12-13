import { defineConfig, devices } from "@playwright/test";

// End-to-end tests against a running stack (see README "End-to-end tests").
// E2E_BASE_URL: the app, e.g. http://localhost (docker compose + Caddy) or http://localhost:3000.
// The mock server (fake tender portal + fake Gemini API) is started here; the stack must point
// GEMINI_BASE_URL at it.
const mockPort = Number(process.env.E2E_MOCK_PORT ?? 4010);

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./e2e/.results",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: [["list"], ["html", { open: "never", outputFolder: "e2e/.report" }]],
  globalSetup: "./e2e/global-setup.ts",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    timezoneId: "Asia/Karachi",
    ...devices["Desktop Chrome"],
    viewport: { width: 1440, height: 1000 },
  },
  webServer: {
    command: "node e2e/mock-server.mjs",
    url: `http://127.0.0.1:${mockPort}/health`,
    reuseExistingServer: true,
    stdout: "pipe",
  },
});
