import { describe, expect, it } from "vitest";

import { aiProblem } from "@/lib/ai-status";

describe("aiProblem", () => {
  it("says nothing for finished, queued or running steps", () => {
    for (const s of ["done", "pending", "running", "none", "", null, undefined]) {
      expect(aiProblem(s, "anything")).toBeNull();
    }
  });

  it("explains quota waits and shows when the step runs again", () => {
    const p = aiProblem("waiting_quota", "AI quota exhausted until 2026-12-15T08:05:00+00:00");
    expect(p?.title).toMatch(/busy or today's free AI quota is used up/);
    expect(p?.detail).toMatch(/runs again automatically after/);
    expect(p?.tone).toBe("warning");
  });

  it("explains quota waits without a time (provider errors only)", () => {
    const p = aiProblem("waiting_quota", "gemini:gemini-3.5-flash-lite: ProviderUnavailable");
    expect(p?.detail).toMatch(/when the AI is available/);
    expect(p?.detail).not.toMatch(/ProviderUnavailable/);
  });

  it("keeps the confidential reason as it is", () => {
    const p = aiProblem("ai_unavailable", "Confidential account: not sent to the AI");
    expect(p?.title).toBe("AI is off for this record");
    expect(p?.detail).toBe("Confidential account: not sent to the AI");
  });

  it("points the user to the Admin when no provider is configured", () => {
    expect(aiProblem("ai_unavailable", "No AI provider configured")?.detail).toMatch(/Settings → AI/);
  });

  it("covers unusable answers", () => {
    expect(aiProblem("needs_review", "schema error")?.title).toBe("The AI answer could not be used");
    expect(aiProblem("failed", null)?.tone).toBe("destructive");
  });
});
