import { type Browser, type BrowserContext, devices, expect, type Page, test } from "@playwright/test";

import { apiAs, poll, type Role, stateFile } from "./helpers";

// Phase 5 story (AN-01..AN-03, NFR-03, NFR-13). The Director opens the dashboard: the tiles
// match the API, the period can change, every chart has a table view and a CSV download.
// Lists export to CSV with the list's own permission (Marketing cannot export proposals).
// The Monday digest job reaches the Directors once per week. The dashboard and the alerts
// work on a phone-sized screen.
test.describe.configure({ mode: "serial" });

type Overview = {
  period: { start: string; end: string };
  tenders: { found: number; relevant: number; won: number };
  pipeline: { open_count: number };
  regulatory: { total: number };
};
type JobRun = { id: string; status: string };
type Notification = { id: string; title: string; link: string | null; type: string };

const contexts: BrowserContext[] = [];

async function pageAs(browser: Browser, role: Role, options: Record<string, unknown> = {}): Promise<Page> {
  const context = await browser.newContext({ storageState: stateFile(role), acceptDownloads: true, ...options });
  contexts.push(context);
  return context.newPage();
}

test.afterEach(async () => {
  await Promise.all(contexts.splice(0).map((c) => c.close()));
});

test("Director reads the dashboard, switches the period, views a table and downloads chart data", async ({
  browser,
  baseURL,
}) => {
  const director = await apiAs("director", baseURL!);
  const api90 = (await (await director.get("/api/v1/analytics/overview")).json()) as Overview;
  await director.dispose();

  const page = await pageAs(browser, "director");
  await page.goto("/analytics");
  await expect(page.getByRole("heading", { name: "Analytics" })).toBeVisible();
  await expect(page.getByTestId("analytics-period")).toHaveText(`${api90.period.start} to ${api90.period.end}`);
  await expect(page.getByTestId("tile-tenders")).toContainText(String(api90.tenders.found));
  await expect(page.getByTestId("tile-regulatory")).toContainText(String(api90.regulatory.total));
  await expect(page.getByTestId("tile-pipeline")).toContainText(`${api90.pipeline.open_count} open`);
  for (const title of ["Tenders per week", "Tender funnel", "Pipeline value by stage", "Regulatory items by score", "Outreach"]) {
    await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
  }

  // A longer period: the API is asked again and the header says so.
  await page.getByRole("button", { name: "12 months" }).click();
  await expect(page.getByTestId("analytics-period")).not.toHaveText(`${api90.period.start} to ${api90.period.end}`);

  // Table view of a chart (values readable without colour).
  const funnel = page.getByTestId("chart-tender-funnel");
  await funnel.getByRole("button", { name: "Table" }).click();
  await expect(funnel.getByRole("columnheader", { name: "Step" })).toBeVisible();
  await expect(funnel.getByRole("row")).toHaveCount(5);

  // Chart data as CSV (AN-03), for the period shown.
  const weekly = page.getByTestId("chart-tenders-per-week");
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    weekly.getByTestId("export-analytics_tenders_by_week").click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^analytics_tenders_by_week-\d{8}-\d{4}\.csv$/);
  const text = (await download.createReadStream().then(async (s) => {
    const chunks: Buffer[] = [];
    for await (const c of s) chunks.push(c as Buffer);
    return Buffer.concat(chunks).toString("utf-8");
  })) as string;
  expect(text.replace(/^﻿/, "").split(/\r?\n/)[0]).toBe("week,found,relevant");
  expect(text.split(/\r?\n/).filter(Boolean).length).toBeGreaterThan(40); // about 53 weeks
});

test("Lists export to CSV with each list's own permission", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "marketing");
  await page.goto("/tenders");
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("export-tenders").click()]);
  expect(download.suggestedFilename()).toMatch(/^tenders-.*\.csv$/);

  await page.goto("/analytics"); // Analytics: every role reads it
  await expect(page.getByRole("heading", { name: "Analytics" })).toBeVisible();

  const marketing = await apiAs("marketing", baseURL!);
  expect((await marketing.get("/api/v1/export/proposals.csv")).status()).toBe(403);
  expect((await marketing.get("/api/v1/export/tenders.csv")).status()).toBe(200);
  await marketing.dispose();

  const coord = await apiAs("bid_coordinator", baseURL!);
  expect((await coord.get("/api/v1/export/product_leads.csv")).status()).toBe(403);
  await coord.dispose();

  // Every export is in the audit log (Director reads the audit log).
  const director = await apiAs("director", baseURL!);
  const audit = (await (await director.get("/api/v1/audit", { params: { action: "export", page_size: 20 } })).json()) as {
    items: { action: string; entity_type: string | null }[];
  };
  expect(audit.items.some((a) => a.action === "export" && a.entity_type === "tenders")).toBe(true);
  await director.dispose();
});

test("The Monday digest reaches the Directors once per week", async ({ browser, baseURL }) => {
  const admin = await apiAs("admin", baseURL!);
  for (let i = 0; i < 2; i++) {
    // Twice, like a retry: the second run must not notify again.
    const res = await admin.post("/api/v1/jobs/run", {
      data: { job_name: "weekly_digest" },
      headers: { "X-CSRF-Token": admin.csrf },
    });
    expect(res.status()).toBe(202);
    const started = (await res.json()) as JobRun;
    const done = await poll(async () => {
      const runs = (await (await admin.get("/api/v1/jobs/runs", { params: { job_name: "weekly_digest" } })).json()) as {
        items: JobRun[];
      };
      const mine = runs.items.find((r) => r.id === started.id);
      return mine && ["success", "failed", "partial"].includes(mine.status) ? mine : undefined;
    });
    expect(done.status).toBe("success");
  }
  await admin.dispose();

  const director = await apiAs("director", baseURL!);
  const list = (await (await director.get("/api/v1/notifications", { params: { page_size: 100 } })).json()) as {
    items: Notification[];
  };
  const digests = list.items.filter((n) => n.type === "weekly_digest");
  const titles = new Set(digests.map((n) => n.title));
  expect(digests.length).toBeGreaterThan(0);
  expect(digests.length).toBe(titles.size); // one per week, never twice
  expect(digests[0]!.link).toBe("/analytics");
  await director.dispose();

  // Other roles do not get it.
  const bd = await apiAs("bd_executive", baseURL!);
  const bdList = (await (await bd.get("/api/v1/notifications", { params: { page_size: 100 } })).json()) as {
    items: Notification[];
  };
  expect(bdList.items.some((n) => n.type === "weekly_digest")).toBe(false);
  await bd.dispose();

  // The Director opens it from the notification centre.
  const page = await pageAs(browser, "director");
  await page.goto("/notifications");
  await expect(page.getByText(digests[0]!.title).first()).toBeVisible();
});

test("Phone-sized screen: dashboard, alerts and the menu work without sideways scrolling", async ({ browser }) => {
  const page = await pageAs(browser, "director", { ...devices["iPhone 13"], defaultBrowserType: undefined });
  for (const path of ["/analytics", "/notifications", "/tenders"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `${path} scrolls sideways by ${overflow}px`).toBeLessThanOrEqual(1);
  }
  await page.getByRole("button", { name: "Menu" }).click();
  await page.getByRole("link", { name: "Analytics" }).click();
  await expect(page).toHaveURL(/\/analytics$/);
});
