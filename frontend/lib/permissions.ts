// Mirrors the backend permission levels returned by GET /auth/me. The backend always enforces
// permissions; the frontend only hides what a user cannot use.

export type Area =
  | "settings"
  | "knowledge_base"
  | "tenders"
  | "regulatory"
  | "accounts"
  | "architect_assist"
  | "product_lane"
  | "content"
  | "analytics"
  | "audit";

export type Level = "R" | "W" | "A";

export const ROLES = [
  { value: "admin", label: "Admin" },
  { value: "director", label: "Director" },
  { value: "architect", label: "Architect" },
  { value: "bd_executive", label: "BD Executive" },
  { value: "bid_coordinator", label: "Bid Coordinator" },
  { value: "marketing", label: "Marketing" },
] as const;

export function can(
  me: { roles: string[]; permissions: Record<string, string[]> } | undefined,
  area: Area,
  level: Level,
): boolean {
  if (!me) return false;
  const levels = me.permissions[area] ?? [];
  if (level === "R") return levels.length > 0;
  if (level === "W") return levels.includes("W");
  return levels.includes("A") || me.roles.includes("admin");
}

export function roleLabel(role: string): string {
  return ROLES.find((r) => r.value === role)?.label ?? role;
}
