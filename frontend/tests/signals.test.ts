import { describe, expect, it } from "vitest";

import { issueLabel, signalTypeLabel, websiteSummary } from "@/lib/signals";

describe("signals", () => {
  it("names signal types and website issues", () => {
    expect(signalTypeLabel("manual")).toBe("Added by hand");
    expect(signalTypeLabel("other")).toBe("other");
    expect(issueLabel("not_mobile")).toBe("Not mobile friendly");
  });

  it("summarises a website check", () => {
    expect(websiteSummary(null)).toBe("Not checked yet.");
    expect(websiteSummary({ skipped: "robots", issues: [] })).toContain("asks crawlers");
    expect(websiteSummary({ reachable: false, issues: [] })).toBe("The site could not be reached.");
    expect(websiteSummary({ reachable: true, issues: [] })).toBe("No problems found.");
    expect(websiteSummary({ issues: ["no_https", "stale"] })).toBe("No HTTPS, Not updated recently");
  });
});
