import { type Browser, type BrowserContext, expect, type Page, test } from "@playwright/test";

import { type Role, stateFile } from "./helpers";

// Pilot support (docs/NEXT-STEPS.md): report a problem (ENG-03), speed to lead (ENG-05),
// test alert (ENG-06), pilot usage (ENG-04) and the alert e-mail card (ENG-02). The e2e stack
// has no SMTP and no Telegram token, so the test alert must say so in plain words.
test.describe.configure({ mode: "serial" });

const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);
const contexts: BrowserContext[] = [];
const run = Date.now().toString(36);

async function pageAs(browser: Browser, role: Role): Promise<Page> {
  const context = await browser.newContext({ storageState: stateFile(role) });
  contexts.push(context);
  return context.newPage();
}

test.afterEach(async () => {
  await Promise.all(contexts.splice(0).map((c) => c.close()));
});

test("a Marketing user reports a problem with a screenshot and the Admin triages it", async ({ browser }) => {
  const user = await pageAs(browser, "marketing");
  await user.goto("/tenders", { waitUntil: "networkidle" });
  await user.getByRole("button", { name: /Report a problem/ }).click();
  const dialog = user.getByRole("dialog");
  await dialog.getByLabel("Type").selectOption("problem");
  await dialog.getByLabel("What happened?").fill(`E2E ${run}: the board does not load`);
  // A file that is not an image is refused before sending.
  await dialog.getByLabel("Screenshot (optional)").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
  await expect(dialog.getByText("Choose a PNG or JPEG image.")).toBeVisible();
  await dialog.getByLabel("Screenshot (optional)").setInputFiles({ name: "shot.png", mimeType: "image/png", buffer: PNG });
  await dialog.getByRole("button", { name: "Send" }).click();
  await expect(dialog.getByText("The Admin has been told.")).toBeVisible();
  await dialog.getByRole("button", { name: "Close" }).first().click();

  const admin = await pageAs(browser, "admin");
  await admin.goto("/admin/feedback");
  const item = admin.getByTestId("feedback-item").filter({ hasText: `E2E ${run}` });
  await expect(item).toBeVisible();
  await expect(item.getByText("/tenders", { exact: true })).toBeVisible();
  await expect(item.getByRole("link", { name: "Open screenshot" })).toBeVisible();
  await item.getByLabel("Status").selectOption("triaged");
  await expect(item.locator("span", { hasText: /^Triaged$/ })).toBeVisible();
  await item.getByLabel("Admin note").fill("Reproduced on staging");
  await item.getByRole("button", { name: "Save note" }).click();
  await admin.reload();
  await expect(admin.getByTestId("feedback-item").filter({ hasText: `E2E ${run}` }).getByLabel("Admin note")).toHaveValue(
    "Reproduced on staging",
  );

  // Marketing cannot open the Admin list, and the link is not in its menu.
  await user.goto("/");
  await expect(user.getByRole("navigation").getByRole("link", { name: "Feedback" })).toHaveCount(0);
});

test("an architect logs a phone inquiry and presses First contact made", async ({ browser }) => {
  const page = await pageAs(browser, "architect");
  await page.goto("/inquiries", { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Log inquiry" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Channel").selectOption("phone");
  await dialog.getByLabel("Name", { exact: true }).fill(`Lead ${run}`);
  await dialog.getByRole("textbox", { name: "Company" }).fill(`Speed Traders ${run}`);
  await dialog.getByRole("textbox", { name: "Phone" }).fill("+92 300 5550101");
  await dialog.getByLabel("What they asked for").fill("Wants a quote for inventory software");
  await dialog.getByRole("button", { name: "Save inquiry" }).click();
  await expect(dialog).toBeHidden();

  const row = page.getByTestId("inquiry-row").filter({ hasText: `Lead ${run}` });
  await expect(row.getByText(/^Waiting/)).toBeVisible(); // nobody has called yet
  await page.getByRole("button", { name: "First contact made" }).click();
  await expect(page.getByTestId("first-contact-done")).toContainText("First contact made after");
  await expect(page.getByRole("button", { name: "First contact made" })).toHaveCount(0);
  await expect(row.getByText(/^Waiting/)).toHaveCount(0);
  await expect(row.getByText(/min$/).first()).toBeVisible();
});

test("a user sends a test alert and sees what each channel did", async ({ browser }) => {
  const page = await pageAs(browser, "bd_executive");
  await page.goto("/profile", { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Send test alert" }).click();
  const results = page.getByTestId("test-alert-results");
  await expect(results.getByText("Shown in your notifications.")).toBeVisible();
  await expect(results.getByText("SMTP_HOST is not set on the server.")).toBeVisible();
  await expect(results.getByText(/TELEGRAM_BOT_TOKEN is not set on the server\./)).toBeVisible();
  await page.goto("/notifications");
  await expect(page.getByText("Test alert from Novu Deal Radar").first()).toBeVisible();
});

test("Pilot usage lists the users and the speed to lead; only Settings readers open it", async ({ browser }) => {
  const admin = await pageAs(browser, "admin");
  await admin.goto("/admin/usage");
  await expect(admin.getByRole("heading", { name: "Pilot usage" })).toBeVisible();
  const speed = admin.locator("div.rounded-lg").filter({ has: admin.getByRole("heading", { name: "Speed to lead" }) });
  await expect(speed.getByText(/^1 of \d+$/)).toBeVisible(); // the inquiry contacted above
  const architect = admin.getByTestId("usage-user").filter({ hasText: "E2E architect" });
  await expect(architect).toBeVisible();
  await admin.getByLabel("Figure by week").selectOption("inquiries_handled");
  await expect(admin.getByRole("heading", { name: "Inquiries handled per week" })).toBeVisible();
  await expect(architect.locator("td").last()).not.toHaveText("0");
  await expect(admin.getByRole("cell", { name: "/tenders" }).first()).toBeVisible();

  const director = await pageAs(browser, "director"); // reads Settings
  await director.goto("/admin/usage");
  await expect(director.getByRole("heading", { name: "Pilot usage" })).toBeVisible();

  const marketing = await pageAs(browser, "marketing");
  await marketing.goto("/admin/usage", { waitUntil: "networkidle" });
  // The address opens, but the API refuses: an error is shown and no user data.
  await expect(marketing.getByRole("alert").filter({ hasText: "Requires R on settings" })).toBeVisible();
  await expect(marketing.getByTestId("usage-user")).toHaveCount(0);
});

test("Admin sees the alert e-mail card and the connection test of a mailbox", async ({ browser }) => {
  const page = await pageAs(browser, "admin");
  await page.goto("/admin/mailboxes", { waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { name: "Alert e-mail (SMTP)" })).toBeVisible();
  await expect(page.getByText("SMTP_HOST missing")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send test e-mail to me" })).toBeDisabled();

  await page.getByRole("button", { name: "Add mailbox" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("E-mail address").fill(`pilot-${run}@novulabs.test`);
  await dialog.getByLabel("IMAP host").fill("imap.invalid");
  await dialog.getByLabel("Password environment variable").fill("MAILBOX_PILOT_E2E_PASSWORD");
  await dialog.getByRole("button", { name: "Add mailbox" }).click();
  await expect(dialog).toBeHidden();
  await page.getByRole("button", { name: `Test connection to pilot-${run}@novulabs.test` }).click();
  // No such variable on the server: the answer names it instead of a Python error.
  await expect(page.getByRole("alert").filter({ hasText: "MAILBOX_PILOT_E2E_PASSWORD" })).toBeVisible();
});
