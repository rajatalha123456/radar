import { describe, expect, it } from "vitest";

import { can, roleLabel } from "@/lib/permissions";

const director = { roles: ["director"], permissions: { settings: ["R"], tenders: ["A"], knowledge_base: ["W"] } };
const admin = { roles: ["admin"], permissions: { settings: ["W"], tenders: ["W"] } };

describe("can", () => {
  it("follows the levels returned by the backend", () => {
    expect(can(director, "settings", "R")).toBe(true);
    expect(can(director, "settings", "W")).toBe(false);
    expect(can(director, "tenders", "A")).toBe(true);
    expect(can(director, "tenders", "W")).toBe(false);
    expect(can(director, "audit", "R")).toBe(false);
  });
  it("lets admins approve", () => {
    expect(can(admin, "tenders", "A")).toBe(true);
  });
  it("denies when not logged in", () => {
    expect(can(undefined, "analytics", "R")).toBe(false);
  });
  it("labels roles", () => {
    expect(roleLabel("bd_executive")).toBe("BD Executive");
  });
});
