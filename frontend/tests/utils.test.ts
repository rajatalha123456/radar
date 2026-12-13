import { describe, expect, it } from "vitest";

import { daysUntil, formatDate, formatDateTime, formatDuration, splitList } from "@/lib/utils";

describe("dates in Pakistan time", () => {
  it("shows date-times in Asia/Karachi", () => {
    // 21:30 UTC is 02:30 the next day in PKT (UTC+5).
    expect(formatDateTime("2026-12-11T21:30:00Z")).toBe("12 Dec 2026, 02:30");
  });
  it("shows plain dates as written", () => {
    expect(formatDate("2027-01-15")).toBe("15 Jan 2027");
    expect(formatDate(null)).toBe("—");
  });
  it("counts days until a date", () => {
    expect(daysUntil("2026-12-21", new Date("2026-12-11T10:00:00Z"))).toBe(10);
    expect(daysUntil("2026-12-10", new Date("2026-12-11T10:00:00Z"))).toBe(-1);
  });
});

describe("helpers", () => {
  it("formats durations", () => {
    expect(formatDuration(250)).toBe("250 ms");
    expect(formatDuration(1500)).toBe("1.5 s");
    expect(formatDuration(125_000)).toBe("2 min 5 s");
    expect(formatDuration(null)).toBe("—");
  });
  it("splits comma lists", () => {
    expect(splitList(" banking, ,fintech ")).toEqual(["banking", "fintech"]);
  });
});
