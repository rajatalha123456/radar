import { type Browser, type BrowserContext, expect, type Page, request, test } from "@playwright/test";

import { apiAs, MOCK_URL, poll, type Role, stateFile } from "./helpers";

// Phase 4 story (PL-01..PL-07, CS-01..CS-03). OUTREACH_SENDING_ENABLED=false in e2e: the
// sender runs fully but every message is "simulated" and nothing is e-mailed.
// Marketing builds a sequence; it cannot send before a Director approves it. Leads come from a
// CSV; a suppressed lead is skipped. After approval the sender job simulates the first step,
// each e-mail carrying an unsubscribe link; one lead unsubscribes, another replies
// "interested" and an opportunity is opened. Content Studio drafts posts from a regulatory
// item and a case study; the Director approves; Marketing copies the text and marks it
// published by hand.
test.describe.configure({ mode: "serial" });

type Meta = { run: string };
type Sequence = { id: string; name: string; status: string };
type Message = { id: string; to_email: string | null; body: string; status: string; reply_category: string | null; opportunity_id: string | null };
type Enrollment = { id: string; contact_email: string | null; status: string };
type JobRun = { id: string; status: string };
type Content = { id: string; title: string; status: string; ai_status: string; body: string };

let meta: Meta;
let run: string;
let productId: string;
let productTitle: string;
let mailboxId: string;
let sequence: Sequence;
let savedOutreach: Record<string, unknown>;
const emails = { a: "", b: "", c: "" };
const companies = { a: "", b: "", c: "" };

const contexts: BrowserContext[] = [];

async function pageAs(browser: Browser, role: Role): Promise<Page> {
  const context = await browser.newContext({ storageState: stateFile(role), permissions: ["clipboard-read", "clipboard-write"] });
  contexts.push(context);
  return context.newPage();
}

async function runJob(baseURL: string, jobName: string): Promise<void> {
  const admin = await apiAs("admin", baseURL);
  const res = await admin.post("/api/v1/jobs/run", { data: { job_name: jobName }, headers: { "X-CSRF-Token": admin.csrf } });
  expect(res.status()).toBe(202);
  const started = (await res.json()) as JobRun;
  await poll(async () => {
    const runs = (await (await admin.get("/api/v1/jobs/runs", { params: { job_name: jobName, page_size: 20 } })).json()) as { items: JobRun[] };
    const mine = runs.items.find((r) => r.id === started.id);
    return mine && ["success", "failed", "partial"].includes(mine.status) ? mine : undefined;
  });
  await admin.dispose();
}

test.afterEach(async () => {
  await Promise.all(contexts.splice(0).map((c) => c.close()));
});

test.beforeAll(async ({ baseURL }) => {
  const ctx = await request.newContext();
  meta = (await (await ctx.get(`${MOCK_URL}/meta`)).json()) as Meta;
  await ctx.dispose();
  run = meta.run;
  companies.a = `E2E Alpha Mills ${run}`;
  companies.b = `E2E Beta Foods ${run}`;
  companies.c = `E2E Gamma Steel ${run}`;
  emails.a = `ali.${run}@alpha-e2e.example`.toLowerCase();
  emails.b = `bina.${run}@beta-e2e.example`.toLowerCase();
  emails.c = `chand.${run}@gamma-e2e.example`.toLowerCase();

  const admin = await apiAs("admin", baseURL!);
  const headers = { "X-CSRF-Token": admin.csrf };
  // Send window open all day, every day, with no gaps, so the job sends at once.
  const settings = (await (await admin.get("/api/v1/settings")).json()) as { values: { outreach: Record<string, unknown> } };
  savedOutreach = settings.values.outreach;
  const patched = await admin.patch("/api/v1/settings", {
    data: { outreach: { ...savedOutreach, window_start: "00:00", window_end: "24:00", working_days: [0, 1, 2, 3, 4, 5, 6], skip_holidays: false, min_gap_minutes: 0, max_jitter_minutes: 0, step_jitter_hours: 0 } },
    headers,
  });
  expect(patched.ok()).toBeTruthy();
  // A send-only outreach mailbox (no IMAP host); its password is never needed in simulated mode.
  const box = await admin.post("/api/v1/mailboxes", {
    data: { email: `outreach.${run}@novulabs.net`.toLowerCase(), smtp_host: "smtp.invalid", secret_ref: "MAILBOX_E2E_PASSWORD", use_for_outreach: true, log_emails: false, daily_limit: 40 },
    headers,
  });
  expect(box.status()).toBe(201);
  mailboxId = ((await box.json()) as { id: string }).id;
  productTitle = `E2E HRMS ${run}`;
  const product = await admin.post("/api/v1/kb/items", {
    data: { type: "product", title: productTitle, body: "Payroll and HR software for mid-sized companies in Pakistan." },
    headers,
  });
  expect(product.status()).toBe(201);
  productId = ((await product.json()) as { id: string }).id;
  await admin.dispose();

  // PL-02: the lead list comes from a CSV; the third lead is on the suppression list.
  const marketing = await apiAs("marketing", baseURL!);
  const csv = ["Company,Contact,Email,City", `${companies.a},Ali Raza,${emails.a},Lahore`, `${companies.b},Bina Shah,${emails.b},Karachi`, `${companies.c},Chand Mir,${emails.c},Multan`].join("\n");
  const imported = await marketing.post(`/api/v1/product-leads/import?product_kb_id=${productId}`, {
    multipart: { file: { name: "leads.csv", mimeType: "text/csv", buffer: Buffer.from(csv) } },
    headers: { "X-CSRF-Token": marketing.csrf },
  });
  expect(imported.ok()).toBeTruthy();
  expect(((await imported.json()) as { created: number }).created).toBe(3);
  const suppressed = await marketing.post("/api/v1/suppression", { data: { email: emails.c, note: "asked by phone" }, headers: { "X-CSRF-Token": marketing.csrf } });
  expect(suppressed.status()).toBe(201);
  await marketing.dispose();
});

test.afterAll(async ({ baseURL }) => {
  const admin = await apiAs("admin", baseURL!);
  const headers = { "X-CSRF-Token": admin.csrf };
  if (savedOutreach) await admin.patch("/api/v1/settings", { data: { outreach: savedOutreach }, headers });
  if (mailboxId) await admin.patch(`/api/v1/mailboxes/${mailboxId}`, { data: { is_active: false, use_for_outreach: false }, headers });
  await admin.dispose();
});

test("Marketing builds a sequence; nothing is sent before a Director approves it", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "marketing");
  await page.goto("/product-lane?tab=sequences");
  await expect(page.getByTestId("sending-banner")).toContainText("Simulated mode");
  await page.getByRole("button", { name: "New sequence" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name").fill(`E2E intro ${run}`);
  await dialog.getByLabel("Product").selectOption({ label: productTitle });
  await expect(dialog.getByTestId("step-preview").first()).toContainText(`${productTitle} for Example Textiles`);
  // A follow-up three days later: replies and unsubscribes must stop it.
  await dialog.getByRole("button", { name: "Add follow-up" }).click();
  await expect(dialog.getByLabel("Step 2 wait days")).toHaveValue("3");
  await dialog.getByRole("button", { name: "Save" }).click();
  const card = page.getByTestId("sequence-card").filter({ hasText: `E2E intro ${run}` });
  await expect(card).toContainText("Draft: not sending");
  await card.getByRole("button", { name: "Ask for approval" }).click();
  await expect(card).toContainText("waiting for approval");
  await expect(card.getByRole("button", { name: "Approve sending" })).toHaveCount(0);

  // Enrol the three leads from the Leads tab; the suppressed one is skipped.
  await page.getByRole("tab", { name: "Leads" }).click();
  await page.getByLabel("Product").selectOption({ label: productTitle });
  await expect(page.getByTestId("lead-row")).toHaveCount(3);
  for (const name of Object.values(companies)) await page.getByLabel(`Select ${name}`).check();
  await page.getByRole("button", { name: "Enrol (3)" }).click();
  const enrol = page.getByRole("dialog");
  await enrol.getByLabel("Sequence").selectOption({ label: `E2E intro ${run} (Draft: not sending)` });
  await enrol.getByLabel("Mailbox").selectOption(mailboxId);
  await enrol.getByRole("button", { name: "Enrol 3 leads" }).click();
  await expect(enrol.getByTestId("enroll-result")).toContainText("2 enrolled.");
  await expect(enrol.getByTestId("enroll-result")).toContainText(`Skipped ${companies.c}: on the suppression list (manual)`);
  await enrol.getByRole("button", { name: "Done" }).click();

  const api = await apiAs("marketing", baseURL!);
  const all = (await (await api.get("/api/v1/sequences")).json()) as Sequence[];
  sequence = all.find((s) => s.name === `E2E intro ${run}`)!;
  expect(sequence.status).toBe("draft");
  await runJob(baseURL!, "outreach_send");
  const messages = (await (await api.get("/api/v1/messages", { params: { sequence_id: sequence.id } })).json()) as { total: number };
  expect(messages.total).toBe(0);
  await api.dispose();
});

test("The Director approves; the sender simulates each e-mail with an unsubscribe link", async ({ browser, baseURL }) => {
  const director = await pageAs(browser, "director");
  await director.goto("/product-lane?tab=sequences");
  const card = director.getByTestId("sequence-card").filter({ hasText: `E2E intro ${run}` });
  await expect(card.getByRole("button", { name: "Edit" })).toHaveCount(0);
  await card.getByRole("button", { name: "Approve sending" }).click();
  await expect(card).toContainText("Approved");

  await runJob(baseURL!, "outreach_send");
  const api = await apiAs("marketing", baseURL!);
  const sent = await poll(async () => {
    const page = (await (await api.get("/api/v1/messages", { params: { sequence_id: sequence.id, direction: "out" } })).json()) as { items: Message[] };
    return page.items.length === 2 ? page.items : undefined;
  });
  expect(sent.every((m) => m.status === "simulated")).toBeTruthy();
  expect(sent.map((m) => m.to_email).sort()).toEqual([emails.a, emails.b].sort());
  for (const m of sent) {
    expect(m.body).toMatch(/\/api\/v1\/inbound\/unsubscribe\/[\w-]{20,}/);
    expect(m.body).toContain("Your recent expansion caught our attention."); // AI first line (mock)
  }

  const marketing = await pageAs(browser, "marketing");
  await marketing.goto("/product-lane?tab=outbox");
  await expect(marketing.getByTestId("message-row").filter({ hasText: emails.b })).toContainText("Simulated (not sent)");

  // B unsubscribes with the link from the e-mail (no login).
  const toB = sent.find((m) => m.to_email === emails.b)!;
  const path = toB.body.match(/\/api\/v1\/inbound\/unsubscribe\/[\w-]+/)![0];
  const visitor = await browser.newContext();
  contexts.push(visitor);
  const page = await visitor.newPage();
  await page.goto(path);
  await page.getByRole("button", { name: "Unsubscribe" }).click();
  await expect(page.getByText("You are unsubscribed")).toBeVisible();

  await marketing.goto("/product-lane?tab=suppression");
  await expect(marketing.getByTestId("suppression-row").filter({ hasText: emails.b })).toContainText("unsubscribe");
  const enrollments = (await (await api.get(`/api/v1/sequences/${sequence.id}/enrollments`)).json()) as Enrollment[];
  expect(enrollments.find((e) => e.contact_email === emails.b)?.status).toBe("unsubscribed");
  await api.dispose();
});

test("An interested reply stops the sequence and opens an opportunity", async ({ browser, baseURL }) => {
  const api = await apiAs("marketing", baseURL!);
  const enrollments = (await (await api.get(`/api/v1/sequences/${sequence.id}/enrollments`)).json()) as Enrollment[];
  const forA = enrollments.find((e) => e.contact_email === emails.a)!;
  // A reply that reached a person by phone or another inbox is pasted in; IMAP replies take
  // the same path (tested in the backend with a fake IMAP server).
  const reply = await api.post(`/api/v1/enrollments/${forA.id}/reply`, {
    data: { subject: "Re: your e-mail", body: "Sounds good, we are interested. Please call me for a demo." },
    headers: { "X-CSRF-Token": api.csrf },
  });
  expect(reply.status()).toBe(201);
  const classified = await poll(async () => {
    const page = (await (await api.get("/api/v1/messages", { params: { sequence_id: sequence.id, direction: "in" } })).json()) as { items: Message[] };
    const m = page.items[0];
    return m?.reply_category === "interested" && m.opportunity_id ? m : undefined;
  });
  const after = (await (await api.get(`/api/v1/sequences/${sequence.id}/enrollments`)).json()) as Enrollment[];
  expect(after.find((e) => e.contact_email === emails.a)?.status).toBe("replied");
  await api.dispose();

  const page = await pageAs(browser, "marketing");
  await page.goto("/product-lane?tab=replies");
  const row = page.getByTestId("message-row").filter({ hasText: "we are interested" }).filter({ hasText: companies.a });
  await expect(row).toContainText("Interested");
  await expect(row).toContainText("Suggested answer (draft, not sent)");
  // Marketing has no Architect Assist access: the link opens the account with its opportunity.
  await row.getByRole("link", { name: "Opportunity" }).click();
  await expect(page).toHaveURL(/\/accounts\/[0-9a-f-]+$/);
  await expect(page.getByText(`${productTitle} - ${companies.a}`).first()).toBeVisible();
  expect(classified.opportunity_id).toBeTruthy();
});

test("Content Studio drafts from a regulatory item and a case study, then approval and manual publishing", async ({ browser, baseURL }) => {
  const admin = await apiAs("admin", baseURL!);
  const headers = { "X-CSRF-Token": admin.csrf };
  const reg = await admin.post("/api/v1/regulatory", {
    data: { regulator: "SBP", title: `E2E circular ${run} on digital onboarding`, ref_no: `E2E-${run}`, text: "Banks must offer digital account opening by 30 June." },
    headers,
  });
  expect(reg.status()).toBe(201);
  const caseStudy = await admin.post("/api/v1/kb/items", {
    data: { type: "case_study", title: `E2E case study ${run}`, body: `${companies.a} cut payroll processing from five days to one with our HRMS.` },
    headers,
  });
  expect(caseStudy.status()).toBe(201);
  const caseId = ((await caseStudy.json()) as { id: string }).id;
  await admin.dispose();

  // From the case study (API): the client's name never reaches the AI or the draft.
  const api = await apiAs("marketing", baseURL!);
  const created = await api.post("/api/v1/content", {
    data: { type: "newsletter", source_type: "case_study", source_id: caseId, generate: true },
    headers: { "X-CSRF-Token": api.csrf },
  });
  expect(created.status()).toBe(201);
  const caseItemId = ((await created.json()) as Content).id;
  const fromCase = await poll(async () => {
    const c = (await (await api.get(`/api/v1/content/${caseItemId}`)).json()) as Content;
    return c.ai_status === "done" ? c : undefined;
  });
  expect(fromCase.status).toBe("draft");
  expect(fromCase.body).not.toContain(companies.a);
  await api.dispose();

  // From the regulatory item (UI), planned for today.
  const today = new Date().toISOString().slice(0, 10);
  const page = await pageAs(browser, "marketing");
  await page.goto("/content");
  await page.getByRole("button", { name: "New idea" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Search sources").fill(`E2E circular ${run}`);
  await dialog.getByLabel("Source", { exact: true }).selectOption({ label: `SBP: E2E circular ${run} on digital onboarding` });
  await dialog.getByLabel("Planned for").fill(today);
  await dialog.getByRole("button", { name: "Save" }).click();
  const editor = page.getByTestId("content-editor");
  await expect(editor.getByLabel("Text")).toHaveValue(/Draft based on E2E circular/, { timeout: 60_000 });
  await expect(editor.getByRole("button", { name: "Copy text" })).toHaveCount(0); // not approved yet
  await editor.getByRole("button", { name: "Ask for approval" }).click();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Calendar" }).click();
  await expect(page.getByTestId("content-calendar")).toContainText(`E2E circular ${run}`);

  const director = await pageAs(browser, "director");
  await director.goto("/content");
  await director.getByTestId("content-row").filter({ hasText: `E2E circular ${run}` }).click();
  await director.getByTestId("content-editor").getByRole("button", { name: "Approve" }).click();
  await expect(director.getByTestId("content-editor")).toContainText("approved");

  await page.goto("/content");
  await page.getByTestId("content-row").filter({ hasText: `E2E circular ${run}` }).click();
  const approved = page.getByTestId("content-editor");
  await approved.getByRole("button", { name: "Copy text" }).click();
  await expect(approved.getByRole("button", { name: "Copied" })).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied).toContain("Draft based on E2E circular");
  await approved.getByLabel(/link to the post/).fill("https://www.linkedin.com/posts/e2e-test");
  await approved.getByRole("button", { name: "Mark as published" }).click();
  await expect(page.getByTestId("content-editor")).toContainText("published");
  await expect(page.getByTestId("content-editor")).toContainText("view post");
});
