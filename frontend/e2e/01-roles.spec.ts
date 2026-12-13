import { expect, test } from "@playwright/test";

import { login, ROLES, type Role } from "./helpers";

// What each role should see in the sidebar (BRD Section 4 matrix) and whether it can add tenders.
const EXPECT: Record<Role, { admin: boolean; accounts: boolean; addTender: boolean }> = {
  admin: { admin: true, accounts: true, addTender: true },
  director: { admin: true, accounts: true, addTender: false },
  architect: { admin: false, accounts: true, addTender: true },
  bd_executive: { admin: false, accounts: true, addTender: true },
  bid_coordinator: { admin: false, accounts: true, addTender: true },
  marketing: { admin: false, accounts: true, addTender: false },
};

for (const role of ROLES) {
  test(`${role} logs in and sees the right screens`, async ({ page }) => {
    await login(page, role);
    const nav = page.getByRole("navigation");
    await expect(nav.getByRole("link", { name: "Tenders", exact: true })).toBeVisible();
    await expect(nav.getByRole("link", { name: "Tender board" })).toBeVisible();
    await expect(nav.getByRole("link", { name: "Accounts" })).toBeVisible({ visible: EXPECT[role].accounts });
    await expect(nav.getByRole("link", { name: "Sources", exact: true })).toBeVisible({ visible: EXPECT[role].admin });
    await expect(nav.getByRole("link", { name: "Tender AI quality" })).toBeVisible({ visible: EXPECT[role].admin });

    await nav.getByRole("link", { name: "Tenders", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Tenders", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add tender" })).toBeVisible({ visible: EXPECT[role].addTender });

    if (!EXPECT[role].admin) {
      // The backend refuses the admin API too, not only the hidden link.
      const status = await page.evaluate(async () => (await fetch("/api/v1/sources")).status);
      expect(status).toBe(403);
    }

    await page.getByRole("button", { name: "Log out" }).click();
    await expect(page).toHaveURL(/\/login/);
  });
}

test("a wrong password is refused", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("e2e.marketing@novulabs.net");
  await page.getByLabel("Password").fill("not-the-password-123");
  await page.getByRole("button", { name: "Sign in" }).click();
  // Next.js adds its own (empty) alert region, so the message is matched by its text too.
  await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password" })).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
});
