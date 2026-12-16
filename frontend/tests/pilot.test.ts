import { describe, expect, it } from "vitest";

import { formatElapsed, leadElapsed } from "@/lib/pilot";

describe("formatElapsed", () => {
  it("formats minutes, hours and days", () => {
    expect(formatElapsed(0)).toBe("0 min");
    expect(formatElapsed(35.4)).toBe("35 min");
    expect(formatElapsed(125)).toBe("2 h 05 min");
    expect(formatElapsed(60 * 27)).toBe("1 d 3 h");
  });
  it("never goes negative", () => {
    expect(formatElapsed(-5)).toBe("0 min");
  });
});

describe("leadElapsed", () => {
  const received = "2026-12-15T05:00:00Z";
  it("counts to the first contact once made", () => {
    const r = leadElapsed(received, "2026-12-15T05:42:00Z", new Date("2026-12-16T00:00:00Z"));
    expect(r).toEqual({ minutes: 42, contacted: true });
  });
  it("counts to now while nobody has called", () => {
    const r = leadElapsed(received, null, new Date("2026-12-15T07:00:00Z"));
    expect(r).toEqual({ minutes: 120, contacted: false });
  });
});
