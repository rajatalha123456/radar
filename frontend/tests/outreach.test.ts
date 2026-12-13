import { describe, expect, it } from "vitest";

import {
  calendarWeeks,
  categoryInfo,
  contentActions,
  messageStatusLabel,
  nextDemoOptions,
  renderTemplate,
  sequenceBadge,
  templateErrors,
  windowSummary,
} from "@/lib/outreach";

describe("sequence templates", () => {
  it("renders known variables and drops empty first lines", () => {
    const body = "Dear {{ first_name }},\n\n{{first_line}}\n\n{{product}} helps {{company}}.";
    expect(renderTemplate(body, { first_name: "Ali", product: "Novu HRMS", company: "Gamma" })).toBe(
      "Dear Ali,\n\nNovu HRMS helps Gamma.",
    );
  });

  it("reports unknown variables like the backend", () => {
    expect(templateErrors("Hi {{first_name}} {{password}} {{password}} {{api}}")).toEqual(["api", "password"]);
    expect(templateErrors("Hi {{company}}")).toEqual([]);
  });

  it("labels sequence states and message states", () => {
    expect(sequenceBadge("draft").label).toBe("Draft: not sending");
    expect(sequenceBadge("approved").variant).toBe("success");
    expect(messageStatusLabel({ status: "simulated", direction: "out", is_bounce: false })).toBe("Simulated (not sent)");
    expect(messageStatusLabel({ status: "received", direction: "in", is_bounce: true })).toBe("Bounce");
    expect(categoryInfo("interested").label).toBe("Interested");
    expect(categoryInfo(null).label).toBe("Not classified");
  });

  it("summarises the sending window", () => {
    expect(windowSummary({ start: "10:00", end: "17:00", working_days: [4, 0, 1, 2, 3], open_now: false, next_open: "" })).toBe(
      "10:00–17:00 PKT, Mon, Tue, Wed, Thu, Fri",
    );
  });
});

describe("demo tracking", () => {
  it("only moves forward", () => {
    expect(nextDemoOptions("none")).toEqual(["booked", "held", "trial", "converted", "no_show", "lost"]);
    expect(nextDemoOptions("trial")).toEqual(["converted", "no_show", "lost"]);
    expect(nextDemoOptions("converted")).toEqual([]);
  });
});

describe("content studio", () => {
  const base = { body: "Text", source_type: "regulatory", brief: null };

  it("offers copy only for approved or published text", () => {
    expect(contentActions({ ...base, status: "draft" }, true, false).copy).toBe(false);
    expect(contentActions({ ...base, status: "approved" }, false, false).copy).toBe(true);
    expect(contentActions({ ...base, status: "published" }, true, true).copy).toBe(true);
  });

  it("lets only approvers approve drafts with text", () => {
    expect(contentActions({ ...base, status: "draft" }, true, false).approve).toBe(false);
    expect(contentActions({ ...base, status: "draft" }, false, true).approve).toBe(true);
    expect(contentActions({ ...base, status: "draft", body: " " }, false, true).approve).toBe(false);
    expect(contentActions({ ...base, status: "approved" }, true, false).publish).toBe(true);
  });

  it("needs an angle before AI writes from nothing", () => {
    expect(contentActions({ body: "", source_type: "manual", brief: "", status: "idea" }, true, false).generate).toBe(false);
    expect(contentActions({ body: "", source_type: "manual", brief: "Tax", status: "idea" }, true, false).generate).toBe(true);
  });

  it("builds Monday-first calendar weeks", () => {
    const weeks = calendarWeeks("2027-01-06", 2); // a Wednesday
    expect(weeks[0]?.[0]).toBe("2027-01-04");
    expect(weeks[1]?.[6]).toBe("2027-01-17");
  });
});
