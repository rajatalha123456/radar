import { describe, expect, it } from "vitest";

import {
  aiStepLabel,
  channelLabel,
  formatAmount,
  linesToTeam,
  linesToTimeline,
  linesToWork,
  type Proposal,
  type ProposalVersion,
  slaSummary,
  versionActions,
  workToLines,
} from "@/lib/assist";

const proposal = (status: Proposal["status"]): Proposal => ({
  id: "p",
  opportunity_id: "o",
  title: "T",
  current_version: 1,
  status,
  sla_start_at: null,
  sla_due_at: null,
  sla_alerts: [],
  sla_breached: false,
  sent_at: null,
  decided_at: null,
  sla: {},
  versions: [],
});

const version = (status: ProposalVersion["status"], ai_status = "done"): ProposalVersion => ({
  id: "v",
  proposal_id: "p",
  version: 1,
  status,
  content: {},
  estimate: {},
  ai_status,
  ai_error: null,
  docx_file_id: null,
  pdf_file_id: null,
  submitted_by: null,
  submitted_at: null,
  approved_by: null,
  approved_at: null,
  review_comments: null,
  created_at: "2027-01-01T00:00:00Z",
});

describe("architect assist", () => {
  it("labels channels and AI steps", () => {
    expect(channelLabel("whatsapp_manual")).toBe("WhatsApp");
    expect(aiStepLabel("waiting_quota")).toEqual({ label: "Waiting for AI quota", variant: "warning" });
    expect(aiStepLabel("done").variant).toBe("success");
  });

  it("parses the work breakdown and reports bad lines", () => {
    const { items, errors } = linesToWork("Design | Architecture | Solution Architect | 40\nbroken line\nBuild | API | Senior Developer | x\n");
    expect(items).toEqual([{ phase: "Design", task: "Architecture", role: "Solution Architect", hours: 40 }]);
    expect(errors).toEqual([2, 3]);
    expect(workToLines(items)).toBe("Design | Architecture | Solution Architect | 40");
    expect(linesToTimeline("Design | 2\nBuild | 6")).toEqual([
      { phase: "Design", weeks: 2 },
      { phase: "Build", weeks: 6 },
    ]);
    expect(linesToTeam("Architect | Design | review")).toEqual([{ role: "Architect", responsibility: "Design | review" }]);
  });

  it("summarises the SLA timer", () => {
    expect(slaSummary(undefined).tone).toBe("muted");
    expect(slaSummary({ running: true, due_at: "x", day: 1, business_days: 5, days_left: 4 })).toEqual({
      text: "Business day 1 of 5 · 4 days left",
      tone: "ok",
    });
    expect(slaSummary({ running: true, due_at: "x", day: 4, business_days: 5, days_left: 1 }).tone).toBe("warn");
    expect(slaSummary({ running: true, due_at: "x", breached: true }).tone).toBe("bad");
    expect(slaSummary({ running: false, due_at: "x", met: true }).text).toBe("Sent within the SLA");
  });

  it("allows only the actions the backend allows", () => {
    const architect = { canWrite: true, canApprove: false };
    const director = { canWrite: false, canApprove: true };
    expect(versionActions(proposal("draft"), version("draft"), architect)).toMatchObject({ edit: true, submit: true, decide: false, markSent: false });
    expect(versionActions(proposal("draft"), version("draft", "running"), architect)).toMatchObject({ edit: false, submit: false });
    expect(versionActions(proposal("in_review"), version("in_review"), architect)).toMatchObject({ edit: false, newVersion: false });
    expect(versionActions(proposal("in_review"), version("in_review"), director)).toMatchObject({ decide: true, edit: false });
    expect(versionActions(proposal("approved"), version("approved"), architect)).toMatchObject({ markSent: true, edit: false });
    expect(versionActions(proposal("sent"), version("approved"), architect)).toMatchObject({ markSent: false, outcome: true, newVersion: false });
  });

  it("formats amounts", () => {
    expect(formatAmount(1360000)).toBe("1,360,000");
    expect(formatAmount(null)).toBe("—");
  });
});
