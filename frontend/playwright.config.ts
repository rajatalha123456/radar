import { defineConfig, devices } from "@playwright/test";

// End-to-end tests. Run them with `make e2e-local` (backend/scripts/e2e_run.py) or `make e2e`:
// both give every run a fresh database and mock server (see README "End-to-end tests").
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
  // The mock server is never reused: a leftover one from an earlier run answers with that run's
  // ID, and the tests then collide with its records. backend/scripts/e2e_run.py starts a fresh
  // mock itself (E2E_MOCK_EXTERNAL=1); otherwise Playwright starts one and fails if the port is
  // already taken.
  webServer: process.env.E2E_MOCK_EXTERNAL
    ? undefined
    : {
        command: "node e2e/mock-server.mjs",
        url: `http://127.0.0.1:${mockPort}/health`,
        reuseExistingServer: false,
        stdout: "pipe",
      },
});
