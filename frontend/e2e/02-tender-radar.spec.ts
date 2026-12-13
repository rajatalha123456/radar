import { readFileSync } from "node:fs";

import { type Browser, type BrowserContext, expect, type Page, test } from "@playwright/test";

import { apiAs, type MockMeta, mockMeta, poll, PORTAL_URL, type Role, stateFile } from "./helpers";

// One story, in order: the Admin adds a source and runs it, the crawler and the (mock) AI create
// scored tenders, people filter, correct, decide, build the checklist and the bid pack, and the
// quality report shows the corrections and the alert.
test.describe.configure({ mode: "serial" });

type TenderRow = { id: string; title: string; score: number | null; ai_status: string; is_it_related: boolean | null };

let meta: MockMeta;
let sourceName: string;
let mainTender: TenderRow;

// Contexts opened by a test are closed after it, so they do not pile up in the shared browser.
const contexts: BrowserContext[] = [];

async function pageAs(browser: Browser, role: Role): Promise<Page> {
  const context = await browser.newContext({ storageState: stateFile(role) });
  contexts.push(context);
  return context.newPage();
}

test.afterEach(async () => {
  await Promise.all(contexts.splice(0).map((c) => c.close()));
});

// A card on the page, found by its heading.
function card(page: Page, heading: RegExp) {
  return page.locator("div.rounded-lg").filter({ has: page.getByRole("heading", { name: heading }) });
}

function sourceCard(page: Page) {
  return page.locator("div.rounded-lg").filter({ has: page.getByRole("heading", { name: sourceName }) });
}

test.beforeAll(async () => {
  meta = await mockMeta();
  sourceName = `E2E portal ${meta.run}`;
});

test("Admin adds a table source and runs it now", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "admin");
  await page.goto("/admin/sources");
  await expect(page.getByRole("heading", { name: "Sources" })).toBeVisible();
  // The two seeded portals are listed.
  await expect(page.getByRole("heading", { name: /Federal PPRA/ })).toBeVisible();

  await page.getByRole("button", { name: "Add source" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill(sourceName);
  await dialog.getByLabel("Adapter").selectOption("generic_table");
  await dialog.getByLabel("Base URL").fill(PORTAL_URL);
  await dialog.getByLabel("Config (JSON)").fill(
    JSON.stringify({
      list_url: "tenders",
      row_selector: "table#tenders tbody tr",
      required_field: "external_ref",
      required_pattern: "^E2E-",
      fields: {
        external_ref: "td:nth-child(1)",
        title: "td:nth-child(2)",
        agency_name: "td:nth-child(3)",
        published_at: "td:nth-child(4)",
        closing_at: "td:nth-child(5)",
      },
      attachments: { advert: "td:nth-child(6) a::attr(href)" },
      max_pages: 1,
    }),
  );
  await dialog.getByRole("button", { name: "Add source" }).click();
  await expect(dialog).toBeHidden();

  const card = sourceCard(page);
  await expect(card.getByText("Not run yet")).toBeVisible();
  await card.getByRole("button", { name: "Run now" }).click();
  await expect(card.getByText("Crawl queued")).toBeVisible();

  // The worker crawls the mock portal (3 s between requests) and the AI pipeline scores the tenders.
  const api = await apiAs("admin", baseURL!);
  const rows = await poll(async () => {
    const res = await api.get("/api/v1/tenders", { params: { q: `E2E-${meta.run}`, page_size: 10 } });
    const items = ((await res.json()) as { items: TenderRow[] }).items;
    const settled = items.length === 3 && items.every((t) => ["done", "filtered_out"].includes(t.ai_status));
    return settled ? items : undefined;
  }, 150_000);
  await api.dispose();
  mainTender = rows.find((t) => t.title.startsWith("Core banking"))!;
  expect(mainTender.score).toBe(86);
  expect(rows.find((t) => t.title.startsWith("Construction"))!.is_it_related).toBe(false);

  await page.reload();
  await expect(sourceCard(page).getByText("Healthy")).toBeVisible();
});

test("tender list filters and saved views", async ({ browser }) => {
  const page = await pageAs(browser, "bid_coordinator");
  await page.goto("/tenders");
  const rows = page.locator("tbody tr");
  await page.getByLabel("Search tenders").fill(`E2E-${meta.run}`);
  await expect(rows).toHaveCount(3);

  await page.getByLabel("IT only").check();
  await expect(rows).toHaveCount(2);
  await expect(page.getByText(/Construction of boundary wall/)).toBeHidden();

  await page.getByLabel("IT only").uncheck();
  await page.getByLabel("Minimum score").selectOption("70");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("86");

  await page.getByRole("button", { name: "Reviewing", exact: true }).click();
  await expect(page.getByText("No tenders match these filters.")).toBeVisible();
  await page.getByRole("button", { name: "Reviewing", exact: true }).click();
  await expect(rows).toHaveCount(2);

  await page.getByRole("combobox", { name: "Sector" }).selectOption("banking-fintech");
  await expect(rows).toHaveCount(2); // the AI put both IT tenders in banking

  // Save the view, reload (filters reset), then apply it again.
  await page.getByPlaceholder("Name this view").fill(`Banking 70+ ${meta.run}`);
  await page.getByRole("button", { name: "Save view" }).click();
  await page.reload();
  await expect(page.getByLabel("Minimum score")).toHaveValue("");
  await page.getByRole("button", { name: `Banking 70+ ${meta.run}`, exact: true }).click();
  await expect(page.getByLabel("Minimum score")).toHaveValue("70");
  await expect(page.getByLabel("Search tenders")).toHaveValue(`E2E-${meta.run}`);
  await expect(rows).toHaveCount(2);

  await rows.filter({ hasText: "Core banking" }).getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`/tenders/${mainTender.id}$`));
});

test("tender detail: AI badges, field correction and score correction", async ({ browser }) => {
  const page = await pageAs(browser, "architect");
  await page.goto(`/tenders/${mainTender.id}`);
  const aiBadge = (label: string) => page.locator("dt").filter({ hasText: label }).getByTitle(/Filled by AI/);

  await expect(page.getByRole("heading", { level: 1 })).toContainText("Core banking");
  await expect(aiBadge("Category")).toBeVisible();
  await expect(aiBadge("Bid security")).toBeVisible();
  await expect(page.locator("dd").filter({ hasText: "PKR 150,000" })).toBeVisible();
  await expect(page.getByText("Matches NovuLabs' core banking")).toBeVisible();

  await page.getByRole("button", { name: "Edit details" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Category", { exact: true }).fill("Core banking implementation");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.locator("dd").filter({ hasText: "Core banking implementation" })).toBeVisible();
  await expect(aiBadge("Category")).toHaveCount(0); // corrected: badge gone
  await expect(aiBadge("Bid security")).toBeVisible(); // untouched AI value keeps its badge

  await page.getByRole("button", { name: "Correct score" }).click();
  await page.getByLabel("Score (0-100)").fill("78");
  await page.getByLabel("Why").fill("Core banking is a strong fit, but the bid security is high.");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Score corrected 86 → 78")).toBeVisible();
});

test("Go/No-Go: assistant check, Director decision, then Preparing", async ({ browser }) => {
  const architect = await pageAs(browser, "architect");
  await architect.goto(`/tenders/${mainTender.id}`);

  // Preparing needs a Go decision first.
  await architect.getByRole("button", { name: "Change stage" }).click();
  let dialog = architect.getByRole("dialog");
  await dialog.getByLabel("New stage").selectOption("preparing");
  await dialog.getByLabel("Reason").fill("Start the proposal");
  await dialog.getByRole("button", { name: "Change stage" }).click();
  await expect(dialog.getByRole("alert")).toContainText(/Go/i);
  await dialog.getByRole("button", { name: "Close" }).click();

  await architect.getByRole("button", { name: "Run eligibility check" }).click();
  await expect(architect.getByText("AI suggestion")).toBeVisible({ timeout: 60_000 });
  const panel = architect
    .locator("div.rounded-lg")
    .filter({ has: architect.getByRole("heading", { name: /Go\/No-Go/ }) });
  await expect(panel.getByText("Registered with FBR for income tax and sales tax")).toBeVisible();
  await expect(panel.getByText("Audited financial statements for the last 3 years")).toBeVisible();
  await expect(architect.getByRole("button", { name: "Record decision" })).toHaveCount(0);

  // A BD Executive can write tenders but cannot decide.
  const bd = await pageAs(browser, "bd_executive");
  await bd.goto(`/tenders/${mainTender.id}`);
  await expect(bd.getByText("AI suggestion")).toBeVisible();
  await expect(bd.getByRole("button", { name: "Record decision" })).toHaveCount(0);

  const director = await pageAs(browser, "director");
  await director.goto(`/tenders/${mainTender.id}`);
  await expect(director.getByRole("button", { name: "Edit details" })).toHaveCount(0); // A, not W
  await director.getByRole("button", { name: "Go", exact: true }).click();
  await director.getByLabel("Reason", { exact: true }).fill("Strong fit with our core banking product.");
  await director.getByRole("button", { name: "Record decision" }).click();
  await expect(director.getByRole("button", { name: "Change decision" })).toBeVisible();
  await expect(director.getByText("Decision: Go. Strong fit with our core banking product.")).toBeVisible();

  // A Go decision moves the tender to Preparing by itself (D-68); the timeline says why.
  await architect.reload();
  await expect(architect.getByText("Preparing", { exact: true }).first()).toBeVisible();
  await expect(architect.getByText("Stage New → Preparing: Go/No-Go decision: Strong fit")).toBeVisible();
  // People move it on by hand from there.
  await architect.getByRole("button", { name: "Change stage" }).click();
  dialog = architect.getByRole("dialog");
  await dialog.getByLabel("New stage").selectOption("submitted");
  await dialog.getByLabel("Reason").fill("Bid submitted on the portal");
  await dialog.getByRole("button", { name: "Change stage" }).click();
  await expect(dialog).toBeHidden();
  await expect(architect.getByText("Stage Preparing → Submitted: Bid submitted on the portal")).toBeVisible();
});

test("compliance checklist and bid pack download", async ({ browser }) => {
  const page = await pageAs(browser, "bid_coordinator");
  await page.goto(`/tenders/${mainTender.id}`);
  const checklist = card(page, /Compliance checklist/);
  await checklist.getByRole("button", { name: "Build checklist" }).click();
  await expect(checklist.getByText("NTN certificate", { exact: true })).toBeVisible();
  await expect(checklist.getByText(/0\/\d+ ready/)).toBeVisible();

  await checklist.getByLabel("Status of Company profile").selectOption("ready");
  await expect(checklist.getByText(/1\/\d+ ready/)).toBeVisible();
  await checklist.getByPlaceholder("Add an item…").fill("Signed integrity pact");
  await checklist.getByRole("button", { name: "Add", exact: true }).click();
  await expect(checklist.getByText("Signed integrity pact")).toBeVisible();

  await page.getByRole("button", { name: "Bid pack" }).click();
  await expect(page.getByText("Bid pack ready:")).toBeVisible();
  for (const [link, ext] of [
    ["Outline and checklist (DOCX)", ".docx"],
    ["All documents (ZIP)", ".zip"],
  ] as const) {
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: link }).click()]);
    expect(download.suggestedFilename()).toMatch(new RegExp(`\\${ext}$`));
    const bytes = readFileSync((await download.path())!);
    expect(bytes.length).toBeGreaterThan(500);
    expect(bytes.subarray(0, 2).toString()).toBe("PK"); // DOCX and ZIP are both zip archives
  }
});

test("the Director got the instant alert; the quality report shows corrections and latency", async ({
  browser,
  baseURL,
}) => {
  const director = await pageAs(browser, "director");
  await director.goto("/notifications");
  await expect(director.getByText(`New tender scored 86: Core banking software and digital channels E2E-${meta.run}`)).toBeVisible();

  // Wait until the report itself has this run's two corrections and its alert, so the page check
  // below never races a slow worker or API (the report lists the newest corrections first).
  type Report = {
    extraction: { recent_corrections: { tender_id: string; field: string }[] };
    alerts: { items: { tender_id: string }[] };
  };
  const api = await apiAs("admin", baseURL!);
  await poll(async () => {
    const report = (await (await api.get("/api/v1/reports/tender-quality")).json()) as Report;
    const fields = report.extraction.recent_corrections.filter((c) => c.tender_id === mainTender.id).map((c) => c.field);
    const alerted = report.alerts.items.some((a) => a.tender_id === mainTender.id);
    return fields.includes("category") && fields.includes("score") && alerted ? true : undefined;
  }, 60_000);
  await api.dispose();

  const admin = await pageAs(browser, "admin");
  await admin.goto("/admin/tender-quality");
  await expect(admin.getByRole("heading", { name: "Tender AI quality" })).toBeVisible();
  const fields = admin.getByRole("table", { name: "Accuracy per field" });
  await expect(fields.getByRole("row").filter({ hasText: "Category" })).toBeVisible();
  const corrections = admin.getByRole("table", { name: "Recent corrections" });
  const ours = corrections.getByRole("row").filter({ hasText: `E2E-${meta.run}` });
  await expect(ours.filter({ hasText: "Category" })).toContainText("Software development");
  await expect(ours.filter({ hasText: "Category" })).toContainText("Core banking implementation");
  await expect(ours.filter({ hasText: "Score" })).toContainText("86");
  await expect(ours.filter({ hasText: "Score" })).toContainText("78");
  const alerts = admin.getByRole("table", { name: "Alerted tenders" });
  await expect(alerts.getByRole("row").filter({ hasText: `Core banking software and digital channels E2E-${meta.run}` })).toBeVisible();
});

test("Admin disables the test source so it stops running", async ({ browser }) => {
  const page = await pageAs(browser, "admin");
  await page.goto("/admin/sources");
  await sourceCard(page).getByRole("button", { name: `Edit ${sourceName}` }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Enabled").uncheck();
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(sourceCard(page).getByText("Disabled")).toBeVisible();
  await expect(sourceCard(page).getByRole("button", { name: "Run now" })).toBeDisabled();
});
