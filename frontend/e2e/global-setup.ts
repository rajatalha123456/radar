import { mkdirSync } from "node:fs";

import { type FullConfig, request } from "@playwright/test";

import { ADMIN_EMAIL, ADMIN_PASSWORD, emailFor, PASSWORD, ROLES, type Role, stateFile } from "./helpers";

// Creates (or resets) one user per role and saves a logged-in browser state for each.
export default async function globalSetup(config: FullConfig): Promise<void> {
  const baseURL = config.projects[0]?.use.baseURL ?? "http://localhost";
  mkdirSync("e2e/.auth", { recursive: true });

  const admin = await request.newContext({ baseURL });
  const res = await admin.post("/api/v1/auth/login", { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
  if (!res.ok()) {
    throw new Error(`Admin login failed (${res.status()}). Set E2E_ADMIN_EMAIL and E2E_ADMIN_PASSWORD.`);
  }
  await admin.storageState({ path: stateFile("admin") });
  const csrf = (await admin.storageState()).cookies.find((c) => c.name === "ndr_csrf")?.value ?? "";
  const headers = { "X-CSRF-Token": csrf };

  for (const role of ROLES.filter((r): r is Exclude<Role, "admin"> => r !== "admin")) {
    const email = emailFor(role);
    const found = await admin.get("/api/v1/users", { params: { q: email } });
    const existing = ((await found.json()) as { items: { id: string; email: string }[] }).items.find(
      (u) => u.email === email,
    );
    const body = { name: `E2E ${role.replace("_", " ")}`, roles: [role], password: PASSWORD, is_active: true };
    const saved = existing
      ? await admin.patch(`/api/v1/users/${existing.id}`, { data: body, headers })
      : await admin.post("/api/v1/users", { data: { ...body, email, is_active: undefined }, headers });
    if (!saved.ok()) throw new Error(`Could not save user ${email}: ${saved.status()} ${await saved.text()}`);

    const ctx = await request.newContext({ baseURL });
    const login = await ctx.post("/api/v1/auth/login", { data: { email, password: PASSWORD } });
    if (!login.ok()) throw new Error(`Login failed for ${email}: ${login.status()}`);
    await ctx.storageState({ path: stateFile(role) });
    await ctx.dispose();
  }
  await admin.dispose();
}
