import { describe, expect, it } from "vitest";

import {
  addDays,
  barWidth,
  byCurrency,
  compactMoney,
  csvUrl,
  fullMoney,
  label,
  pct,
  periodFor,
  todayPkt,
} from "@/lib/analytics";

describe("analytics helpers", () => {
  it("uses the Pakistan date, not the browser's", () => {
    // 20:30 UTC on 13 Dec is 01:30 on 14 Dec in Pakistan.
    expect(todayPkt(new Date("2026-12-13T20:30:00Z"))).toBe("2026-12-14");
    expect(todayPkt(new Date("2026-12-13T18:59:00Z"))).toBe("2026-12-13");
  });

  it("builds inclusive periods", () => {
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
    expect(periodFor(90, new Date("2026-12-14T04:00:00Z"))).toEqual({ start: "2026-09-16", end: "2026-12-14" });
    expect(periodFor(1, new Date("2026-12-14T04:00:00Z"))).toEqual({ start: "2026-12-14", end: "2026-12-14" });
  });

  it("formats rates and money", () => {
    expect(pct(null)).toBe("–");
    expect(pct(0.5)).toBe("50%");
    expect(pct(2 / 3)).toBe("67%");
    expect(compactMoney({ currency: "PKR", value: "3500000.00" })).toBe("PKR 3.5M");
    expect(compactMoney({ currency: "USD", value: "20000.00" })).toBe("USD 20K");
    expect(fullMoney("PKR", "2500000.00")).toBe("PKR 2,500,000");
  });

  it("keeps small bars visible and empty bars empty", () => {
    expect(barWidth(0, 10)).toBe(0);
    expect(barWidth(5, 0)).toBe(0);
    expect(barWidth(10, 10)).toBe(100);
    expect(barWidth(1, 10_000)).toBe(1);
  });

  it("never mixes currencies", () => {
    const groups = byCurrency([
      { currency: "PKR", v: 1 },
      { currency: "USD", v: 2 },
      { currency: "PKR", v: 3 },
    ]);
    expect(Object.keys(groups).sort()).toEqual(["PKR", "USD"]);
    expect(groups.PKR?.map((r) => r.v)).toEqual([1, 3]);
  });

  it("labels keys and builds export links", () => {
    expect(label("discovery_call")).toBe("Discovery call");
    expect(csvUrl("tenders", { q: "erp", status: ["new", "reviewing"], sector: "" })).toBe(
      "/api/v1/export/tenders.csv?q=erp&status=new&status=reviewing",
    );
    expect(csvUrl("analytics_tenders_by_week", { start: "2026-12-01", end: "2026-12-13" })).toBe(
      "/api/v1/export/analytics_tenders_by_week.csv?start=2026-12-01&end=2026-12-13",
    );
  });
});
