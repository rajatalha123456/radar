import { type Browser, type BrowserContext, expect, type Page, test } from "@playwright/test";

import { apiAs, type MockMeta, mockMeta, poll, type Role, stateFile } from "./helpers";

// Phase 2 story for the Account Map (AM-01..AM-07, AM-10, AM-11): a BD Executive adds an account,
// a contact, an interaction, an opportunity and a task, moves the deal on the pipeline board,
// imports a CSV with a near-duplicate and merges it.
test.describe.configure({ mode: "serial" });

let meta: MockMeta;
let accountName: string;
let accountId: string;
let oppTitle: string;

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

function card(page: Page, heading: string) {
  return page.locator("div.rounded-lg").filter({ has: page.getByRole("heading", { name: heading, exact: true }) });
}

test.beforeAll(async () => {
  meta = await mockMeta();
  accountName = `E2E Bank ${meta.run}`;
  oppTitle = `Core banking upgrade ${meta.run}`;
});

test("a BD Executive adds an account with a contact, an interaction, an opportunity and a task", async ({ browser }) => {
  const page = await pageAs(browser, "bd_executive");
  await page.goto("/accounts");
  await page.getByRole("button", { name: "Add account" }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill(accountName);
  await dialog.getByLabel("Account type").selectOption("bank");
  await dialog.getByLabel("City").fill("Karachi");
  await dialog.getByRole("group", { name: "Sectors" }).getByRole("button", { name: "Banking and Fintech" }).click();
  await dialog.getByRole("button", { name: "Add account" }).click();
  await expect(page).toHaveURL(/\/accounts\/[0-9a-f-]{36}$/);
  accountId = page.url().split("/").pop()!;
  await expect(page.getByRole("heading", { level: 1 })).toContainText(accountName);

  await card(page, "Contacts").getByRole("button", { name: "Add" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill("Ayesha Khan");
  await dialog.getByLabel("Designation").fill("Head of IT");
  await dialog.getByLabel("Role in buying").selectOption("decision_maker");
  await dialog.getByLabel("E-mail").fill(`ayesha.${meta.run}@example.com`);
  await dialog.getByLabel("Source of the data").fill("Business card, Fintech Expo");
  await dialog.getByRole("button", { name: "Add contact" }).click();
  await expect(dialog).toBeHidden();
  await expect(card(page, "Contacts").getByText("Ayesha Khan")).toBeVisible();

  const timeline = card(page, "Timeline");
  await timeline.getByLabel("Interaction type").selectOption("call");
  await timeline.getByLabel("With contact").selectOption({ label: "Ayesha Khan" });
  await timeline.getByLabel("Subject").fill("Introductory call about core banking");
  await timeline.getByRole("button", { name: "Log interaction" }).click();
  await expect(timeline.getByText("Introductory call about core banking")).toBeVisible();

  await card(page, "Opportunities").getByRole("button", { name: "Add" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Title").fill(oppTitle);
  await dialog.getByLabel("Value").fill("5000000");
  await dialog.getByRole("button", { name: "Add opportunity" }).click();
  await expect(dialog).toBeHidden();
  await expect(card(page, "Opportunities").getByText(oppTitle)).toBeVisible();

  // A task that is already overdue (due yesterday) is highlighted (AM-06).
  await card(page, "Open tasks").getByRole("button", { name: "Add" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Task").fill(`Send proposal ${meta.run}`);
  const yesterday = new Date(Date.now() - 86_400_000);
  const local = new Date(yesterday.getTime() - yesterday.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
  await dialog.getByLabel("Due").fill(local);
  await dialog.getByRole("button", { name: "Add task" }).click();
  await expect(dialog).toBeHidden();
  const task = card(page, "Open tasks").getByTestId("task-row").filter({ hasText: `Send proposal ${meta.run}` });
  await expect(task.getByText("Overdue")).toBeVisible();

  // Warmth is computed from the contact and the interaction (AM-07).
  await expect(page.getByRole("heading", { name: /^Warmth \d+$/ })).toBeVisible();
});

test("the deal moves on the pipeline board by drag and drop", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "bd_executive");
  await page.goto("/pipeline");
  await page.getByLabel("Search opportunities").fill(meta.run);
  const lead = page.getByRole("region", { name: "Lead column" });
  const proposal = page.getByRole("region", { name: "Proposal column" });
  const cardEl = lead.getByTestId("opportunity-card").filter({ hasText: oppTitle });
  await expect(cardEl).toBeVisible();
  await expect(lead).toContainText("PKR 5,000,000");

  await cardEl.dragTo(proposal);
  await expect(proposal.getByTestId("opportunity-card").filter({ hasText: oppTitle })).toBeVisible();

  const api = await apiAs("bd_executive", baseURL!);
  const stage = await poll(async () => {
    const res = await api.get("/api/v1/opportunities", { params: { q: meta.run } });
    const o = ((await res.json()) as { items: { title: string; stage: string }[] }).items.find((i) => i.title === oppTitle);
    return o?.stage === "proposal" ? o.stage : undefined;
  }, 15_000);
  expect(stage).toBe("proposal");

  // Keyboard-friendly path: the stage menu on the card.
  await proposal.getByLabel(`Stage of ${oppTitle}`).selectOption("negotiation");
  await expect(page.getByRole("region", { name: "Negotiation column" }).getByText(oppTitle)).toBeVisible();

  // The list view shows the same deal.
  await page.getByRole("button", { name: "List" }).click();
  await expect(page.getByRole("row").filter({ hasText: oppTitle })).toContainText("Negotiation");

  // The stage change is on the account timeline.
  await page.goto(`/accounts/${accountId}`);
  await expect(card(page, "Timeline")).toContainText(/moved to negotiation/i);
});

test("a CSV import reports a near-duplicate, and the two accounts are merged", async ({ browser }) => {
  const page = await pageAs(browser, "bd_executive");
  await page.goto("/accounts");
  await page.getByRole("button", { name: "Import CSV" }).click();
  const dialog = page.getByRole("dialog");
  const csv = `name,type,city\n"E2E Bankk ${meta.run}",bank,Karachi\n"E2E Leasing ${meta.run}",other,Lahore\n`;
  await dialog.getByLabel("CSV file").setInputFiles({ name: "accounts.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await dialog.getByRole("button", { name: "Import" }).click();
  await expect(dialog.getByRole("status")).toContainText("2 created");
  await expect(dialog.getByText("Possible duplicates")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.goto("/accounts/duplicates");
  const accounts = card(page, "Accounts");
  const pair = accounts.getByTestId("duplicate-pair").filter({ hasText: `E2E Bankk ${meta.run}` }).filter({ hasText: accountName });
  await expect(pair).toBeVisible();
  await pair.getByRole("button", { name: `Keep “${accountName}”` }).click();
  await expect(pair).toHaveCount(0);

  // The duplicate is gone from the list; the kept account still has its contact and deal.
  await page.goto("/accounts");
  await page.getByLabel("Search accounts").fill(`E2E Bankk ${meta.run}`);
  await expect(page.getByRole("link", { name: `E2E Bankk ${meta.run}` })).toHaveCount(0);
  await page.goto(`/accounts/${accountId}`);
  await expect(card(page, "Contacts").getByText("Ayesha Khan")).toBeVisible();
});

test("Marketing can read accounts but not change them", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "marketing");
  await page.goto(`/accounts/${accountId}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(accountName);
  await expect(page.getByRole("button", { name: "Edit" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Log interaction" })).toHaveCount(0);

  const api = await apiAs("marketing", baseURL!);
  const res = await api.post("/api/v1/accounts", { data: { name: "Not allowed", type: "bank" }, headers: { "X-CSRF-Token": api.csrf } });
  expect(res.status()).toBe(403);
});
