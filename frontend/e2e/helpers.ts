import { type APIRequestContext, expect, type Page, request } from "@playwright/test";

export const ROLES = ["admin", "director", "architect", "bd_executive", "bid_coordinator", "marketing"] as const;
export type Role = (typeof ROLES)[number];

export const PASSWORD = process.env.E2E_USER_PASSWORD ?? "E2e-Role-Passphrase-4711";
export const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL ?? "admin@novulabs.net";
export const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? "Admin-Local-12345";
export const MOCK_URL = `http://127.0.0.1:${process.env.E2E_MOCK_PORT ?? 4010}`;
// Where the crawler (backend worker) reaches the mock portal. From Docker: host.docker.internal.
export const PORTAL_URL = process.env.E2E_PORTAL_URL ?? `${MOCK_URL}/portal`;

export function emailFor(role: Role): string {
  return role === "admin" ? ADMIN_EMAIL : `e2e.${role}@novulabs.net`;
}
export function passwordFor(role: Role): string {
  // After global setup the admin has its own password (forced first change), passed in the env.
  return role === "admin" ? (process.env.E2E_ADMIN_PASSWORD ?? ADMIN_PASSWORD) : PASSWORD;
}
export const stateFile = (role: Role) => `e2e/.auth/${role}.json`;

export type MockMeta = { run: string; tenders: { ref: string; title: string; agency: string }[] };

export async function mockMeta(): Promise<MockMeta> {
  const ctx = await request.newContext();
  const meta = (await (await ctx.get(`${MOCK_URL}/meta`)).json()) as MockMeta;
  await ctx.dispose();
  return meta;
}

// An API client logged in as a role (cookies from the saved state, CSRF header on writes).
export async function apiAs(role: Role, baseURL: string): Promise<APIRequestContext & { csrf: string }> {
  const ctx = await request.newContext({ baseURL, storageState: stateFile(role) });
  const state = await ctx.storageState();
  const csrf = state.cookies.find((c) => c.name === "ndr_csrf")?.value ?? "";
  return Object.assign(ctx, { csrf });
}

export async function login(page: Page, role: Role): Promise<void> {
  await page.goto("/login", { waitUntil: "networkidle" }); // hydrated, so the click is handled by the app
  await page.getByLabel("Email").fill(emailFor(role));
  await page.getByLabel("Password").fill(passwordFor(role));
  await page.getByRole("button", { name: /log in|sign in/i }).click();
  await expect(page.getByRole("navigation")).toBeVisible();
}

export async function poll<T>(fn: () => Promise<T | undefined>, timeoutMs = 90_000, everyMs = 2000): Promise<T> {
  const end = Date.now() + timeoutMs;
  for (;;) {
    const value = await fn();
    if (value !== undefined) return value;
    if (Date.now() > end) throw new Error("Timed out waiting for the condition");
    await new Promise((r) => setTimeout(r, everyMs));
  }
}

// The mock regulator site (Phase 2), next to the mock portal.
export const REGULATOR_URL = PORTAL_URL.replace(/\/portal\/?$/, "/regulator");

export type Phase2Meta = MockMeta & {
  notices: { ref: string; title: string; deadline: number | null }[];
  institutions: string[];
};

export async function phase2Meta(): Promise<Phase2Meta> {
  return (await mockMeta()) as Phase2Meta;
}

export async function userId(role: Role, baseURL: string): Promise<string> {
  const api = await apiAs(role, baseURL);
  const me = (await (await api.get("/api/v1/auth/me")).json()) as { id: string };
  await api.dispose();
  return me.id;
}

// The mock news feed and company website (Phase 2b).
export const SIGNALS_URL = PORTAL_URL.replace(/\/portal\/?$/, "/signals");

export type SignalsMeta = MockMeta & { company: string };

export async function signalsMeta(): Promise<SignalsMeta> {
  return (await mockMeta()) as SignalsMeta;
}
