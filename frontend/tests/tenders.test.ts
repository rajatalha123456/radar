import { describe, expect, it } from "vitest";

import { buildUrl } from "@/lib/api";
import {
  daysLeftLabel,
  DEFAULT_FILTERS,
  deleteView,
  describeEvent,
  filtersToQuery,
  formatMoney,
  humanize,
  loadViews,
  pktLocalToIso,
  saveView,
  scoreVariant,
  stageLabel,
  type TenderEvent,
  VIEWS_KEY,
} from "@/lib/tenders";

function memoryStore() {
  const data = new Map<string, string>();
  return {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
  };
}

const event = (type: string, data: Record<string, unknown>): TenderEvent => ({
  id: "e1",
  type,
  data,
  created_by: null,
  created_at: "2026-12-12T05:00:00Z",
});

describe("score and deadline badges", () => {
  it("colours scores by the alert threshold", () => {
    expect(scoreVariant(85)).toBe("success");
    expect(scoreVariant(70)).toBe("success");
    expect(scoreVariant(69)).toBe("warning");
    expect(scoreVariant(40)).toBe("warning");
    expect(scoreVariant(10)).toBe("secondary");
    expect(scoreVariant(null)).toBe("outline");
  });
  it("labels days left", () => {
    expect(daysLeftLabel(null)).toEqual({ text: "no deadline", variant: "outline" });
    expect(daysLeftLabel(-2).text).toBe("closed");
    expect(daysLeftLabel(0)).toEqual({ text: "closes today", variant: "destructive" });
    expect(daysLeftLabel(1)).toEqual({ text: "1 day left", variant: "destructive" });
    expect(daysLeftLabel(5)).toEqual({ text: "5 days left", variant: "warning" });
    expect(daysLeftLabel(20).variant).toBe("secondary");
  });
});

describe("labels", () => {
  it("names stages and values", () => {
    expect(stageLabel("go_no_go")).toBe("Go/No-Go");
    expect(stageLabel("unknown")).toBe("unknown");
    expect(humanize("exchange_companies")).toBe("Exchange companies");
    expect(humanize(null)).toBe("—");
  });
  it("formats money", () => {
    expect(formatMoney("1500000.00")).toBe("PKR 1,500,000");
    expect(formatMoney(2500.5, "USD")).toBe("USD 2,500.5");
    expect(formatMoney(null)).toBe("—");
  });
  it("converts Pakistan local time to ISO", () => {
    expect(pktLocalToIso("2027-01-18T13:00")).toBe("2027-01-18T13:00:00+05:00");
    expect(pktLocalToIso("")).toBeUndefined();
  });
});

describe("timeline events", () => {
  it("describes stage changes, decisions and corrigenda", () => {
    expect(describeEvent(event("stage_change", { from: "new", to: "reviewing", reason: "Looks relevant" }))).toBe(
      "Stage New → Reviewing: Looks relevant",
    );
    expect(describeEvent(event("decision", { decision: "no_go", reason: "No ISO cert" }))).toBe(
      "Decision: No-Go. No ISO cert",
    );
    expect(
      describeEvent(event("corrigendum", { changes: { closing_at: { old: "a", new: "b" } }, note: null })),
    ).toBe("Corrigendum: closing at");
    expect(describeEvent(event("ai", { score_corrected: { old: 40, new: 75 } }))).toBe("Score corrected 40 → 75");
    expect(describeEvent(event("reminder", { days_left: 3 }))).toBe("Deadline reminder sent (3 days left)");
    expect(describeEvent(event("something_new", {}))).toBe("Something new");
  });
});

describe("filters", () => {
  it("drops empty filters and repeats stages", () => {
    const url = buildUrl(
      "/tenders",
      filtersToQuery({ ...DEFAULT_FILTERS, q: "  core banking ", stage: ["new", "reviewing"], it_only: false }),
    );
    expect(url).toBe(
      "/api/v1/tenders?q=core+banking&stage=new&stage=reviewing&open_only=true&sort=-score&page=1&page_size=50",
    );
  });
  it("keeps a zero minimum score", () => {
    expect(filtersToQuery({ min_score: 0 }).min_score).toBe(0);
  });
});

describe("saved views in localStorage", () => {
  it("saves, replaces, sorts and deletes views", () => {
    const store = memoryStore();
    expect(loadViews(store)).toEqual([]);
    saveView("Banking 70+", { sector: "banking", min_score: 70 }, store);
    saveView("All open", { open_only: true }, store);
    const views = saveView("Banking 70+", { sector: "banking", min_score: 80 }, store);
    expect(views.map((v) => v.name)).toEqual(["All open", "Banking 70+"]);
    expect(views[1]?.filters.min_score).toBe(80);
    expect(deleteView("All open", store).map((v) => v.name)).toEqual(["Banking 70+"]);
  });
  it("ignores corrupt storage", () => {
    const store = memoryStore();
    store.setItem(VIEWS_KEY, "{not json");
    expect(loadViews(store)).toEqual([]);
    store.setItem(VIEWS_KEY, JSON.stringify([{ name: 1 }, { name: "ok", filters: {} }]));
    expect(loadViews(store)).toEqual([{ name: "ok", filters: {} }]);
  });
});

describe("quality report formatting", () => {
  it("formats percentages, latencies and values", async () => {
    const { formatLatency, formatPercent, formatValue } = await import("@/lib/tenders");
    expect(formatPercent(0.9234)).toBe("92.3%");
    expect(formatPercent(null)).toBe("—");
    expect(formatLatency(42)).toBe("42 s");
    expect(formatLatency(900)).toBe("15 min");
    expect(formatLatency(3 * 3600 + 600)).toBe("3 h 10 min");
    expect(formatLatency(26 * 3600)).toBe("1 d 2 h");
    expect(formatValue(["a", "b"])).toBe("a; b");
    expect(formatValue({ email: "x" })).toBe('{"email":"x"}');
    expect(formatValue(null)).toBe("—");
  });
});
