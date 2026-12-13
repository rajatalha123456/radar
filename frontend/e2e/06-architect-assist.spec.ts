import { type Browser, type BrowserContext, expect, type Page, request, test } from "@playwright/test";

import { apiAs, MOCK_URL, poll, type Role, stateFile } from "./helpers";

// Phase 3 story (AA-01..AA-08): the website form sends an inquiry; it becomes an account,
// contact and Lead opportunity routed to the architect, with a research brief. The architect
// generates the NDA, records the discovery call (audio transcribed by the mock Whisper and
// turned into notes), drafts the proposal, submits it; the Director approves; the architect
// exports it and marks it sent within the SLA.
test.describe.configure({ mode: "serial" });

const SECRET = process.env.E2E_INQUIRY_SECRET ?? "e2e-inquiry-secret";

type Meta = { run: string; bank: string; transcript: string };
type Inquiry = { id: string; brief_status: string; opportunity_id: string; architect_name: string | null; brief: { company_summary?: string } | null };

let meta: Meta;
let inquiry: Inquiry;

const contexts: BrowserContext[] = [];

async function pageAs(browser: Browser, role: Role): Promise<Page> {
  const context = await browser.newContext({ storageState: stateFile(role) });
  contexts.push(context);
  return context.newPage();
}

// A short silent WAV file (16 kHz mono), like a phone recording.
function wav(seconds = 2, rate = 16000): Buffer {
  const samples = seconds * rate;
  const buf = Buffer.alloc(44 + samples * 2);
  buf.write("RIFF", 0);
  buf.writeUInt32LE(36 + samples * 2, 4);
  buf.write("WAVE", 8);
  buf.write("fmt ", 12);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(rate, 24);
  buf.writeUInt32LE(rate * 2, 28);
  buf.writeUInt16LE(2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write("data", 36);
  buf.writeUInt32LE(samples * 2, 40);
  return buf;
}

test.afterEach(async () => {
  await Promise.all(contexts.splice(0).map((c) => c.close()));
});

test.beforeAll(async () => {
  const ctx = await request.newContext();
  meta = (await (await ctx.get(`${MOCK_URL}/meta`)).json()) as Meta;
  await ctx.dispose();
});

test("The website form creates an inquiry with a research brief for the architect", async ({ baseURL }) => {
  const site = await request.newContext({ baseURL });
  const wrong = await site.post("/api/v1/inbound/inquiry", { data: { email: "x@gmail.com" }, headers: { "X-Webhook-Secret": "wrong" } });
  expect(wrong.status()).toBe(401);
  const res = await site.post("/api/v1/inbound/inquiry", {
    data: {
      name: "Sara Khan",
      email: `sara.${meta.run}@gmail.com`,
      phone: "+92 300 0000000",
      company: meta.bank,
      message: "We need a goAML reporting module for our core banking system.",
    },
    headers: { "X-Webhook-Secret": SECRET },
  });
  expect(res.status()).toBe(202);
  const { id } = (await res.json()) as { id: string };
  await site.dispose();

  const api = await apiAs("architect", baseURL!);
  inquiry = await poll(async () => {
    const got = (await (await api.get(`/api/v1/inquiries/${id}`)).json()) as Inquiry;
    return got.brief_status === "done" ? got : undefined;
  });
  expect(inquiry.architect_name).toBe("E2E architect");
  expect(inquiry.brief?.company_summary).toContain(meta.bank);
  await api.dispose();
});

test("Architect sees the brief and the reply draft in the inquiry list", async ({ browser }) => {
  const page = await pageAs(browser, "architect");
  await page.goto("/inquiries");
  await page.getByLabel("Search inquiries").fill(meta.bank);
  const row = page.getByTestId("inquiry-row").filter({ hasText: meta.bank });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("Ready");
  await row.click();
  await expect(page.getByTestId("research-brief")).toContainText("mid-sized bank");
  await expect(page.getByLabel("Reply draft")).toHaveValue(/Dear Sara Khan,/);
  await page.getByRole("link", { name: "Open workspace" }).click();
  await expect(page.getByRole("heading", { name: `Inquiry: ${meta.bank}` })).toBeVisible();
});

test("Architect generates the NDA, records the call and drafts the proposal", async ({ browser, baseURL }) => {
  const page = await pageAs(browser, "architect");
  await page.goto(`/pipeline/${inquiry.opportunity_id}`);

  // AA-04: NDA from the template.
  await page.getByRole("button", { name: "Generate NDA" }).click();
  const nda = page.getByTestId("nda");
  await expect(nda).toContainText("draft");
  await expect(nda).toContainText(meta.bank);
  await nda.getByRole("button", { name: "Mark as sent" }).click();
  await expect(nda).toContainText("sent");

  // AA-05: the discovery call, its recording, transcript and notes.
  await page.getByRole("button", { name: "Add meeting" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Attendees").fill("Sara Khan");
  await dialog.getByRole("button", { name: "Add meeting" }).click();
  await expect(dialog).toBeHidden();
  const meeting = page.getByTestId("meeting");
  await meeting.getByRole("button", { name: "Mark as held" }).click();
  await expect(meeting).toContainText("Held");
  await expect(page.getByTestId("sla-timer")).toContainText("Business day 0 of 5");

  await meeting.getByLabel("Call recording").setInputFiles({ name: "discovery-call.wav", mimeType: "audio/wav", buffer: wav() });
  await expect(page.getByTestId("call-notes")).toContainText("Manual STR reporting", { timeout: 90_000 });
  await meeting.getByRole("button", { name: "Show" }).click();
  await expect(page.getByTestId("transcript")).toContainText("Temenos T24");

  // AA-06: the proposal draft with the estimate from the rate card.
  await page.getByRole("button", { name: "Draft proposal" }).click();
  await expect(page.getByTestId("estimate")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByLabel("Executive summary")).toHaveValue(/goAML reporting module/);
  await expect(page.getByTestId("estimate")).toContainText("Total: PKR");

  // The architect tightens the summary and saves.
  await page.getByLabel("Executive summary").fill("NovuLabs proposes a goAML reporting module integrated with T24, live before June.");
  await page.getByRole("button", { name: "Save version 1" }).click();
  await expect(page.getByRole("button", { name: "Save version 1" })).toBeDisabled();

  // Not approved yet: the backend refuses Sent.
  const api = await apiAs("architect", baseURL!);
  const ws = (await (await api.get(`/api/v1/opportunities/${inquiry.opportunity_id}/workspace`)).json()) as { proposal: { id: string } };
  const early = await api.post(`/api/v1/proposals/${ws.proposal.id}/sent`, { headers: { "X-CSRF-Token": api.csrf } });
  expect(early.status()).toBe(409);
  await api.dispose();

  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByTestId("proposal")).toContainText("in review");
});

test("Director approves; the architect exports and marks it sent within the SLA", async ({ browser, baseURL }) => {
  const director = await pageAs(browser, "director");
  await director.goto(`/pipeline/${inquiry.opportunity_id}`);
  await director.getByRole("button", { name: "Approve" }).click();
  const dialog = director.getByRole("dialog");
  await dialog.getByLabel("Comments (optional)").fill("Good to go.");
  await dialog.getByRole("button", { name: "Approve" }).click();
  await expect(director.getByTestId("proposal")).toContainText("approved");

  const page = await pageAs(browser, "architect");
  await page.goto(`/pipeline/${inquiry.opportunity_id}`);
  const api = await apiAs("architect", baseURL!);
  const ws = (await (await api.get(`/api/v1/opportunities/${inquiry.opportunity_id}/workspace`)).json()) as { proposal: { id: string } };
  for (const format of ["docx", "pdf"]) {
    const exp = await api.post(`/api/v1/proposals/${ws.proposal.id}/export?format=${format}`, { headers: { "X-CSRF-Token": api.csrf } });
    expect(exp.status()).toBe(200);
    const file = await api.get(`/api/v1/files/${((await exp.json()) as { file_id: string }).file_id}`);
    expect(file.status()).toBe(200);
    const head = (await file.body()).subarray(0, 4).toString("latin1");
    expect(head).toBe(format === "pdf" ? "%PDF" : "PK\u0003\u0004");
  }
  await api.dispose();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "PDF" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.pdf$/);

  await page.getByTestId("proposal").getByRole("button", { name: "Mark as sent" }).click();
  await expect(page.getByTestId("proposal")).toContainText("sent");
  await expect(page.getByTestId("sla-timer")).toContainText("Sent within the SLA");
  const check = await apiAs("architect", baseURL!);
  const after = (await (await check.get(`/api/v1/opportunities/${inquiry.opportunity_id}/workspace`)).json()) as { opportunity: { stage: string } };
  expect(after.opportunity.stage).toBe("proposal");
  await check.dispose();
});

test("Marketing has no Architect Assist access", async ({ browser }) => {
  const page = await pageAs(browser, "marketing");
  await page.goto("/");
  await expect(page.getByRole("navigation").getByRole("link", { name: "Inquiries" })).toHaveCount(0);
});
