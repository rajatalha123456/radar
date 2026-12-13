import { type Browser, type BrowserContext, expect, type Page, test } from "@playwright/test";

import { apiAs, poll, type Role, SIGNALS_URL, signalsMeta, type SignalsMeta, stateFile } from "./helpers";

// Phase 2b story (SG-01..SG-07, SEC-05): the Admin adds a news feed as a signal source, the
// crawler and the (mock) AI turn an item into a scored signal linked to a new account, the BD
// Executive acts on signals in the inbox, checks the company's website and sees KB coverage.
test.describe.configure({ mode: "serial" });

type Sig = {
  id: string;
  title: string;
  ai_status: string;
  opportunity_score: number | null;
  account_id: string | null;
  account_name: string | null;
};

let meta: SignalsMeta;
let signal: Sig;

const contexts: BrowserContext[] = [];

async function pageAs(browser: Browser, role: Role): Promise<Page> {
  const context = await browser.newContext({ storageState: stateFile(role) });
  contexts.push(context);
  return context.newPage();
}

test.afterEach(async () => {
  await Promise.all(contexts.splice(0).map((c) => c.close()));
});

test.beforeAll(async () => {
  meta = await signalsMeta();
});

test("Admin adds a signal source and its item becomes a scored signal", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "admin");
  await page.goto("/admin/sources");
  await page.getByRole("tab", { name: "Signal sources" }).click();
  await page.getByRole("button", { name: "Add source" }).click();
  const dialog = page.getByRole("dialog");
  const name = `E2E news ${meta.run}`;
  await dialog.getByLabel("Name", { exact: true }).fill(name);
  await dialog.getByLabel("Adapter").selectOption("generic_rss");
  await dialog.getByLabel("Base URL").fill(`${SIGNALS_URL}/`);
  await dialog.getByLabel("Config (JSON)").fill(
    JSON.stringify({ feed_url: "feed.xml", signal_type: "growth", source_name: name }),
  );
  await dialog.getByRole("button", { name: "Add source" }).click();
  await expect(dialog).toBeHidden();
  const card = page.locator("div.rounded-lg").filter({ has: page.getByRole("heading", { name }) });
  await card.getByRole("button", { name: "Run now" }).click();
  await expect(card.getByText("Crawl queued")).toBeVisible();

  const api = await apiAs("admin", baseURL!);
  signal = await poll(async () => {
    const res = await api.get("/api/v1/signals", { params: { q: meta.company, status: "all" } });
    const items = ((await res.json()) as { items: Sig[] }).items;
    return items.find((s) => s.ai_status === "done");
  });
  expect(signal.opportunity_score).toBe(82);
  expect(signal.account_name).toBe(meta.company);

  // Disable the test source so it is not crawled again.
  const sources = (await (await api.get("/api/v1/sources", { params: { module: "signal" } })).json()) as { id: string; name: string }[];
  const mine = sources.find((s) => s.name === name)!;
  const off = await api.patch(`/api/v1/sources/${mine.id}`, { data: { enabled: false }, headers: { "X-CSRF-Token": api.csrf } });
  expect(off.status()).toBe(200);
});

test("BD Executive filters the inbox and creates an opportunity", async ({ browser }) => {
  const page = await pageAs(browser, "bd_executive");
  await page.goto("/signals");
  await page.getByLabel("Search signals").fill(meta.company);
  await page.getByRole("combobox", { name: "Signal type" }).selectOption("growth");
  await page.getByRole("combobox", { name: "Sector" }).selectOption("manufacturing");
  await page.getByRole("combobox", { name: "Minimum score" }).selectOption("70");
  await expect(page.getByTestId("signal-item")).toHaveCount(1);

  await page.getByRole("button", { name: signal.title }).click();
  const panel = page.getByTestId("signal-detail");
  await expect(panel).toContainText("Congratulations on the expansion.");
  await panel.getByRole("button", { name: "Create opportunity" }).click();
  await expect(panel.getByText("See the pipeline")).toBeVisible();

  await page.goto("/pipeline");
  await expect(page.getByTestId("opportunity-card").filter({ hasText: meta.company })).toBeVisible();
});

test("manual signals are added to a Product Lane list or dismissed", async ({ browser, baseURL }) => {
  const api = await apiAs("admin", baseURL!);
  const product = `E2E ERP ${meta.run}`;
  const created = await api.post("/api/v1/kb/items", {
    data: { type: "product", title: product, body: "ERP for factories", sectors: ["manufacturing"] },
    headers: { "X-CSRF-Token": api.csrf },
  });
  expect(created.status()).toBe(201);

  const page = await pageAs(browser, "bd_executive");
  const panel = page.getByTestId("signal-detail");
  const add = async (title: string) => {
    await page.goto("/signals");
    await page.getByRole("button", { name: "Add signal" }).click();
    const dialog = page.getByRole("dialog").filter({ has: page.getByRole("heading", { name: "Add a signal" }) });
    await dialog.getByLabel("What did you hear or see?").fill(title);
    await dialog.getByLabel("Company").fill(meta.company);
    await dialog.getByRole("button", { name: "Add signal" }).click();
    await expect(panel).toContainText(title);
    await expect(panel.getByTitle("Relevance score (0-100)")).toHaveText("82");
  };

  await add(`Expo visit ${meta.run}`);
  await panel.getByLabel("Product").selectOption({ label: product });
  await panel.getByRole("button", { name: "Add to Product Lane list" }).click();
  await expect(panel.getByText("Added to a Product Lane list.")).toBeVisible();

  await add(`Rumour ${meta.run}`);
  await panel.getByLabel("Reason for dismissing").fill("Already talking to them");
  await panel.getByRole("button", { name: "Dismiss" }).click();
  await expect(panel.getByText("Dismissed: Already talking to them")).toBeVisible();
});

test("the account shows its signals and website check, and KB coverage shows gaps", async ({ browser, baseURL }) => {
  const api = await apiAs("admin", baseURL!);
  const patched = await api.patch(`/api/v1/accounts/${signal.account_id}`, {
    data: { website: `${SIGNALS_URL}/company` },
    headers: { "X-CSRF-Token": api.csrf },
  });
  expect(patched.status()).toBe(200);

  const page = await pageAs(browser, "bd_executive");
  await page.goto(`/accounts/${signal.account_id}`);
  await expect(page.getByText(signal.title).first()).toBeVisible();
  await page.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByTestId("website-result")).toContainText("Not mobile friendly");

  await page.goto("/kb");
  await page.getByRole("link", { name: "Coverage by sector" }).click();
  await expect(page.getByTestId("coverage-row").filter({ hasText: "Manufacturing" })).toBeVisible();
  await expect(page.getByText(/sectors have gaps/)).toBeVisible();
});
