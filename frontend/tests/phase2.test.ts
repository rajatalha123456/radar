import { describe, expect, it } from "vitest";

import { formatOppValue, groupByStage, moveCard, type Opportunity, personName, warmthVariant } from "@/lib/accounts";
import { type CalendarEntry, groupByMonth, monthLabel } from "@/lib/regulatory";
import { parseKeywords, sectorNames, toggle } from "@/lib/sectors";

function opp(id: string, stage: string, position: number): Opportunity {
  return {
    id,
    stage,
    position,
    title: id,
    account_id: "a",
    account_name: "Acme",
    value: "1000",
    currency: "PKR",
    probability: 10,
  } as Opportunity;
}

describe("pipeline helpers", () => {
  it("groups by stage in position order, with an empty column per stage", () => {
    const g = groupByStage([opp("b", "lead", 2), opp("a", "lead", 1), opp("c", "won", 1)]);
    expect(g.lead?.map((o) => o.id)).toEqual(["a", "b"]);
    expect(g.won?.map((o) => o.id)).toEqual(["c"]);
    expect(g.lost).toEqual([]);
  });

  it("moves a card to another column and renumbers the target column", () => {
    const items = [opp("a", "lead", 1), opp("b", "lead", 2), opp("x", "discovery_call", 1), opp("y", "discovery_call", 2)];
    const moved = moveCard(items, "a", "discovery_call", 1);
    const q = groupByStage(moved).discovery_call ?? [];
    expect(q.map((o) => [o.id, o.position])).toEqual([
      ["x", 1],
      ["a", 2],
      ["y", 3],
    ]);
    expect(groupByStage(moved).lead?.map((o) => o.id)).toEqual(["b"]);
  });

  it("clamps the drop index and ignores unknown cards", () => {
    const items = [opp("a", "lead", 1)];
    expect(moveCard(items, "a", "won", 99)[0]).toMatchObject({ stage: "won", position: 1 });
    expect(moveCard(items, "nope", "won", 0)).toBe(items);
  });

  it("formats values, warmth and people", () => {
    expect(formatOppValue({ value: "2500000", currency: "PKR" })).toBe("PKR 2,500,000");
    expect(formatOppValue({ value: null, currency: "USD" })).toBe("—");
    expect(warmthVariant(75)).toBe("success");
    expect(warmthVariant(40)).toBe("warning");
    expect(warmthVariant(10)).toBe("secondary");
    expect(warmthVariant(null)).toBe("outline");
    expect(personName("1", [{ id: "1", name: "Sara", email: "s@x" }])).toBe("Sara");
    expect(personName(null)).toBe("—");
  });
});

describe("sector helpers", () => {
  it("parses keywords without blanks or case duplicates", () => {
    expect(parseKeywords("goAML, AML\n aml ,, KYC")).toEqual(["goAML", "AML", "KYC"]);
  });

  it("shows names for slugs and keeps unknown slugs", () => {
    expect(sectorNames(["banking-fintech", "space"], [{ slug: "banking-fintech", name: "Banking and Fintech" }])).toBe("Banking and Fintech, space");
    expect(sectorNames([])).toBe("—");
  });

  it("toggles a value", () => {
    expect(toggle(["a"], "b")).toEqual(["a", "b"]);
    expect(toggle(["a", "b"], "a")).toEqual(["b"]);
  });
});

describe("compliance calendar", () => {
  it("groups deadlines by month in date order", () => {
    const e = (date: string): CalendarEntry => ({ date, description: date, item_id: date, regulator: "SBP", title: "t", opportunity_score: 50 });
    const groups = groupByMonth([e("2027-02-03"), e("2027-01-20"), e("2027-01-05")]);
    expect(groups.map(([k, list]) => [k, list.map((x) => x.date)])).toEqual([
      ["2027-01", ["2027-01-05", "2027-01-20"]],
      ["2027-02", ["2027-02-03"]],
    ]);
    expect(monthLabel("2027-01")).toBe("January 2027");
  });
});
