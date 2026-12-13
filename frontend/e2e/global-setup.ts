import { mkdirSync } from "node:fs";

import { type APIRequestContext, type FullConfig, request } from "@playwright/test";

import { ADMIN_EMAIL, ADMIN_PASSWORD, emailFor, PASSWORD, ROLES, type Role, stateFile } from "./helpers";

// Temporary password the Admin sets; each user replaces it at first login (forced change).
const TEMP_PASSWORD = "E2e-Temporary-98765";

async function csrfOf(ctx: APIRequestContext): Promise<Record<string, string>> {
  const csrf = (await ctx.storageState()).cookies.find((c) => c.name === "ndr_csrf")?.value ?? "";
  return { "X-CSRF-Token": csrf };
}

async function changePassword(ctx: APIRequestContext, current: string, next: string): Promise<void> {
  const res = await ctx.post("/api/v1/auth/password", {
    data: { current_password: current, new_password: next },
    headers: await csrfOf(ctx),
  });
  if (!res.ok()) throw new Error(`Password change failed: ${res.status()} ${await res.text()}`);
}

// Creates (or resets) one user per role and saves a logged-in browser state for each.
export default async function globalSetup(config: FullConfig): Promise<void> {
  const baseURL = config.projects[0]?.use.baseURL ?? "http://localhost";
  mkdirSync("e2e/.auth", { recursive: true });

  const admin = await request.newContext({ baseURL });
  const res = await admin.post("/api/v1/auth/login", { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
  if (!res.ok()) {
    throw new Error(`Admin login failed (${res.status()}). Set E2E_ADMIN_EMAIL and E2E_ADMIN_PASSWORD.`);
  }
  // The seeded admin must choose its own password first; tests then use the new one.
  if (((await res.json()) as { must_change_password?: boolean }).must_change_password) {
    const own = `${ADMIN_PASSWORD}-own`;
    await changePassword(admin, ADMIN_PASSWORD, own);
    process.env.E2E_ADMIN_PASSWORD = own; // read by the test workers (helpers.ts)
  }
  await admin.storageState({ path: stateFile("admin") });
  const headers = await csrfOf(admin);

  for (const role of ROLES.filter((r): r is Exclude<Role, "admin"> => r !== "admin")) {
    const email = emailFor(role);
    const found = await admin.get("/api/v1/users", { params: { q: email } });
    const existing = ((await found.json()) as { items: { id: string; email: string }[] }).items.find(
      (u) => u.email === email,
    );
    const body = { name: `E2E ${role.replace("_", " ")}`, roles: [role], password: TEMP_PASSWORD, is_active: true };
    const saved = existing
      ? await admin.patch(`/api/v1/users/${existing.id}`, { data: body, headers })
      : await admin.post("/api/v1/users", { data: { ...body, email, is_active: undefined }, headers });
    if (!saved.ok()) throw new Error(`Could not save user ${email}: ${saved.status()} ${await saved.text()}`);

    const ctx = await request.newContext({ baseURL });
    const login = await ctx.post("/api/v1/auth/login", { data: { email, password: TEMP_PASSWORD } });
    if (!login.ok()) throw new Error(`Login failed for ${email}: ${login.status()}`);
    await changePassword(ctx, TEMP_PASSWORD, PASSWORD); // the forced first change
    await ctx.storageState({ path: stateFile(role) });
    await ctx.dispose();
  }
  await admin.dispose();
}
