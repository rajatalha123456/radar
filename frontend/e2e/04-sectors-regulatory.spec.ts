import { type Browser, type BrowserContext, expect, type Page, test } from "@playwright/test";

import { apiAs, type Phase2Meta, phase2Meta, poll, REGULATOR_URL, type Role, stateFile } from "./helpers";

// Phase 2 story for sectors and Regulatory Watch (SEC-01..04, RW-01..07, RW-09, AM-08):
// the Admin adds a new (non-finance) sector with an owner and a new account type, imports a public
// list of licensed institutions, adds a regulator source for that sector, and the crawler plus the
// (mock) AI turn its notices into scored items linked to those accounts, with tasks for the sector
// owner, an alert, drafts and a compliance-calendar entry.
test.describe.configure({ mode: "serial" });

type RegItem = {
  id: string;
  title: string;
  ai_status: string;
  opportunity_score: number | null;
  impacts?: { account_name: string; task_id: string | null }[];
};

let meta: Phase2Meta;
let sectorName: string;
let sectorSlug: string;
let typeName: string;
let typeSlug: string;
let item: RegItem;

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

function sourceCard(page: Page, name: string) {
  return page.locator("div.rounded-lg").filter({ has: page.getByRole("heading", { name }) });
}

test.beforeAll(async () => {
  meta = await phase2Meta();
  sectorName = `E2E Pharma ${meta.run}`;
  typeName = `E2E Drug maker ${meta.run}`;
});

test("Admin adds a sector with keywords and an owner, and an account type", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "admin");
  await page.goto("/admin/sectors");
  await expect(page.getByRole("heading", { name: "Sectors and account types" })).toBeVisible();
  // The seeded sectors are listed (SEC-01).
  await expect(page.getByTestId("sector-row").filter({ hasText: "Banking and Fintech" })).toBeVisible();

  await page.getByRole("button", { name: "Add sector" }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill(sectorName);
  await dialog.getByLabel("Description").fill("Drug manufacturers and distributors");
  await dialog.getByLabel("Keywords").fill("serialisation, track-and-trace");
  await dialog.getByRole("button", { name: "Add sector" }).click();
  await expect(dialog).toBeHidden();

  const row = page.getByTestId("sector-row").filter({ hasText: sectorName });
  await expect(row).toContainText("serialisation, track-and-trace");
  await row.getByLabel(`Add owner to ${sectorName}`).selectOption({ label: "E2E bd executive" });
  await row.getByRole("button", { name: "Add", exact: true }).click();
  await expect(row.getByText("E2E bd executive")).toBeVisible();

  await page.getByRole("button", { name: "Add account type" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill(typeName);
  await dialog.getByRole("button", { name: "Add account type" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByTestId("account-type-row").filter({ hasText: typeName })).toBeVisible();

  const api = await apiAs("admin", baseURL!);
  const sectors = (await (await api.get("/api/v1/sectors")).json()) as { name: string; slug: string }[];
  sectorSlug = sectors.find((s) => s.name === sectorName)!.slug;
  const types = (await (await api.get("/api/v1/account-types")).json()) as { name: string; slug: string }[];
  typeSlug = types.find((t) => t.name === typeName)!.slug;
  expect(sectorSlug).toMatch(/^e2e-pharma-/);

  // The new sector is offered at once in the tender filters (SEC-04), with no code change.
  await page.goto("/tenders");
  await expect(page.getByRole("combobox", { name: "Sector" }).locator("option", { hasText: sectorName })).toHaveCount(1);
});

test("a role without Settings access can read sectors but not change them", async ({ baseURL }) => {
  const api = await apiAs("bd_executive", baseURL!);
  expect((await api.get("/api/v1/sectors")).status()).toBe(200);
  const res = await api.post("/api/v1/sectors", { data: { name: "Not allowed" }, headers: { "X-CSRF-Token": api.csrf } });
  expect(res.status()).toBe(403);
});

test("Admin imports a public list of licensed institutions as accounts", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "admin");
  await page.goto("/admin/sources");
  await page.getByRole("tab", { name: "Account lists" }).click();
  await page.getByRole("button", { name: "Add source" }).click();
  const dialog = page.getByRole("dialog");
  const name = `E2E licensed list ${meta.run}`;
  await dialog.getByLabel("Name", { exact: true }).fill(name);
  await dialog.getByLabel("Adapter").selectOption("generic_account_list");
  await dialog.getByLabel("Base URL").fill(`${REGULATOR_URL}/`);
  await dialog.getByRole("group", { name: "Source sectors" }).getByRole("button", { name: sectorName }).click();
  await dialog.getByRole("group", { name: "Source account types" }).getByRole("button", { name: typeName }).click();
  await dialog.getByLabel("Config (JSON)").fill(
    JSON.stringify({
      regulator: "E2E-DRAP",
      list_url: "licensed",
      row_selector: "table#licensed tbody tr",
      fields: { name: "td:nth-child(1)", city: "td:nth-child(2)" },
    }),
  );
  await dialog.getByRole("button", { name: "Add source" }).click();
  await expect(dialog).toBeHidden();
  await sourceCard(page, name).getByRole("button", { name: "Run now" }).click();

  const api = await apiAs("admin", baseURL!);
  const accounts = await poll(async () => {
    const res = await api.get("/api/v1/accounts", { params: { type: typeSlug, page_size: 10 } });
    const items = ((await res.json()) as { items: { name: string; city: string | null }[] }).items;
    return items.length === meta.institutions.length ? items : undefined;
  });
  expect(accounts.map((a) => a.name).sort()).toEqual([...meta.institutions].sort());
  expect(accounts[0]!.city).toBe("Lahore");
});

test("a regulator source for the new sector produces scored notices linked to those accounts", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "admin");
  await page.goto("/admin/sources");
  await page.getByRole("tab", { name: "Regulators" }).click();
  await page.getByRole("button", { name: "Add source" }).click();
  const dialog = page.getByRole("dialog");
  const name = `E2E regulator ${meta.run}`;
  await dialog.getByLabel("Name", { exact: true }).fill(name);
  await dialog.getByLabel("Adapter").selectOption("generic_regulatory");
  await dialog.getByLabel("Base URL").fill(`${REGULATOR_URL}/`);
  await dialog.getByRole("group", { name: "Source sectors" }).getByRole("button", { name: sectorName }).click();
  await dialog.getByRole("group", { name: "Source account types" }).getByRole("button", { name: typeName }).click();
  await dialog.getByLabel("Config (JSON)").fill(
    JSON.stringify({
      regulator: "E2E-DRAP",
      list_url: `notices?type=${typeSlug}&sector=${sectorSlug}`,
      row_selector: "table#notices tbody tr",
      fields: {
        ref_no: "td:nth-child(1)",
        title: "td:nth-child(2)",
        url: "td:nth-child(2) a::attr(href)",
        published_at: "td:nth-child(3)",
      },
      fetch_detail: true,
      detail_text: ".notice-body",
      max_items: 10,
    }),
  );
  await dialog.getByRole("button", { name: "Add source" }).click();
  await expect(dialog).toBeHidden();
  const card = sourceCard(page, name);
  await expect(card.getByText("Not run yet")).toBeVisible();
  await card.getByRole("button", { name: "Run now" }).click();
  await expect(card.getByText("Crawl queued")).toBeVisible();

  const api = await apiAs("admin", baseURL!);
  const items = await poll(async () => {
    const res = await api.get("/api/v1/regulatory", { params: { q: `E2E-${meta.run}`, page_size: 10 } });
    const list = ((await res.json()) as { items: RegItem[] }).items;
    return list.length === 2 && list.every((i) => i.ai_status === "done") ? list : undefined;
  }, 120_000);
  item = items.find((i) => i.title.startsWith("Serialisation"))!;
  expect(item.opportunity_score).toBe(82);
  expect(items.find((i) => i.title.startsWith("Updated fee"))!.opportunity_score).toBe(20);

  // Linked to both imported accounts, with a task each (score 82 is above the task threshold).
  const detail = await poll(async () => {
    const d = (await (await api.get(`/api/v1/regulatory/${item.id}`)).json()) as RegItem;
    return d.impacts?.length === 2 && d.impacts.every((i) => i.task_id) ? d : undefined;
  }, 30_000);
  expect(detail.impacts!.map((i) => i.account_name).sort()).toEqual([...meta.institutions].sort());
});

test("the sector owner gets the alert and the tasks, and works the notice", async ({ browser }) => {
  const page = await pageAs(browser, "bd_executive");

  await page.goto("/notifications");
  await expect(page.getByText(`E2E-DRAP notice scored 82: Serialisation`).first()).toBeVisible();

  await page.goto("/");
  const tasks = page.locator("div.rounded-lg").filter({ has: page.getByRole("heading", { name: "My tasks" }) });
  await expect(tasks.getByTestId("task-row").first()).toBeVisible();
  const toAct = page.locator("div.rounded-lg").filter({ has: page.getByRole("heading", { name: "Regulatory notices to act on" }) });
  await expect(toAct.getByRole("link", { name: item.title })).toBeVisible();

  // The card above shows only the ten earliest tasks, so this run's task is looked up by name.
  await page.goto("/tasks");
  await page.getByLabel("Search tasks").fill(`Regulatory follow-up for ${meta.institutions[0]}`);
  await expect(page.getByTestId("task-row")).toHaveCount(1);

  await page.goto("/regulatory");
  await page.getByRole("combobox", { name: "Sector" }).selectOption(sectorSlug);
  await expect(page.getByTestId("regulatory-item")).toHaveCount(2);
  await page.getByRole("combobox", { name: "Minimum score" }).selectOption("60");
  await expect(page.getByTestId("regulatory-item")).toHaveCount(1);
  await page.getByRole("link", { name: item.title }).click();

  await expect(page.getByRole("heading", { level: 1 })).toContainText("Serialisation");
  await expect(page.getByText("Licensed manufacturers must serialise every pack")).toBeVisible();
  await expect(page.getByText("Serial codes on each pack")).toBeVisible();
  await expect(page.getByTestId("impact-row")).toHaveCount(2);
  // The sector came from the source (RW-07) and is shown with how it was set.
  await expect(page.getByText(sectorName).first()).toBeVisible();
  await expect(page.getByLabel("Client advisory")).toHaveValue(/track-and-trace rules/);
  await expect(page.getByLabel("LinkedIn post")).toHaveValue(/Is your plant ready/);

  // A person corrects the score; the AI marker goes away for that field.
  await page.getByRole("button", { name: "Edit" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Opportunity score (0–100)").fill("90");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("90", { exact: true }).first()).toBeVisible();

  await page.getByRole("combobox", { name: "Status" }).selectOption("actioned");
  await expect(page.getByRole("combobox", { name: "Status" })).toHaveValue("actioned");

  // The deadline is on the compliance calendar (RW-06).
  await page.goto("/regulatory/calendar");
  await expect(page.getByTestId("calendar-entry").filter({ hasText: "Serialisation in place" }).first()).toBeVisible();

  // Finish one task from the task list.
  await page.goto("/tasks");
  const row = page.getByTestId("task-row").filter({ hasText: `Regulatory follow-up for ${meta.institutions[0]}` });
  await row.getByRole("button", { name: /Mark done/ }).click();
  await expect(row).toHaveCount(0);
});

test("the account shows the regulatory signal and an AI next best action", async ({ browser, baseURL }) => {
  const api = await apiAs("admin", baseURL!);
  const res = await api.get("/api/v1/accounts", { params: { q: meta.institutions[1]!, page_size: 5 } });
  const account = ((await res.json()) as { items: { id: string }[] }).items[0]!;

  const page = await pageAs(browser, "bd_executive");
  await page.goto(`/accounts/${account.id}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(meta.institutions[1]!);
  await expect(page.getByText(item.title).first()).toBeVisible();

  await page.getByRole("button", { name: /^Suggest/ }).click();
  await expect(page.getByText("Call the account owner's main contact about the track-and-trace deadline")).toBeVisible({ timeout: 60_000 });
});
