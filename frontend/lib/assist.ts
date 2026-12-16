// Architect Assist (AA-01..AA-08) types and helpers. Mirrors backend app/schemas/assist.py.

export const INQUIRY_CHANNELS = [
  { value: "web_form", label: "Website form" },
  { value: "email", label: "E-mail (info@)" },
  { value: "whatsapp_manual", label: "WhatsApp" },
  { value: "phone", label: "Phone" },
] as const;

export const INQUIRY_STATUSES = [
  { value: "new", label: "New" },
  { value: "assigned", label: "Assigned" },
  { value: "contacted", label: "Contacted" },
  { value: "closed", label: "Closed" },
] as const;

export type Brief = {
  company_summary?: string;
  sector?: string | null;
  account_type?: string | null;
  likely_needs?: string[];
  matching_offers?: { kb_id: string; offer: string; why?: string }[];
  history_summary?: string;
  questions_to_ask?: string[];
  confidence?: number;
  website?: string | null;
  website_read?: boolean;
  website_error?: string | null;
};

export type Inquiry = {
  id: string;
  channel: string;
  name: string | null;
  email: string | null;
  phone: string | null;
  company: string | null;
  website: string | null;
  message: string;
  account_id: string | null;
  contact_id: string | null;
  opportunity_id: string | null;
  assigned_architect_id: string | null;
  architect_name: string | null;
  account_name: string | null;
  routing_reason: string | null;
  brief: Brief | null;
  brief_status: string;
  brief_error: string | null;
  brief_at: string | null;
  status: string;
  received_at: string;
  /** Speed to lead (ENG-05): set by "First contact made". */
  first_contact_at: string | null;
  first_contact_by_name: string | null;
  created_at: string;
};

export type CallNotes = {
  summary?: string;
  pain_points?: string[];
  scope?: string[];
  integrations?: string[];
  compliance_needs?: string[];
  budget_signals?: string[];
  timeline?: string;
  stakeholders?: { name: string; role?: string }[];
  open_questions?: string[];
  next_steps?: string[];
  edited?: boolean;
};

export type Meeting = {
  id: string;
  opportunity_id: string;
  type: "discovery" | "follow_up";
  scheduled_at: string | null;
  held_at: string | null;
  attendees: { name: string; role?: string | null; side?: string }[];
  recording_file_id: string | null;
  transcript: string | null;
  transcript_status: string;
  pasted_notes: string | null;
  notes: CallNotes | null;
  notes_status: string;
  ai_error: string | null;
  created_at: string;
};

export type Nda = {
  id: string;
  opportunity_id: string;
  file_id: string | null;
  signed_file_id: string | null;
  status: "draft" | "sent" | "signed";
  fields: Record<string, string | number>;
  sent_at: string | null;
  signed_at: string | null;
  created_at: string;
};

export type WorkItem = { phase: string; task: string; role: string; hours: number };

export type ProposalContent = {
  executive_summary: string;
  understanding_of_needs: string;
  solution: string;
  scope_and_deliverables: string[];
  work_breakdown: WorkItem[];
  timeline: { phase: string; weeks: number }[];
  team: { role: string; responsibility?: string }[];
  assumptions: string[];
  commercials: string;
  support_model: string;
  kb_citations?: string[];
};

export type Estimate = {
  currency: string;
  rows: { role: string; hours: number; rate: number | null; amount: number | null }[];
  total_hours: number;
  total: number;
  unknown_roles: string[];
};

export type ProposalVersion = {
  id: string;
  proposal_id: string;
  version: number;
  status: "draft" | "in_review" | "approved" | "returned";
  content: Partial<ProposalContent>;
  estimate: Partial<Estimate>;
  ai_status: string;
  ai_error: string | null;
  docx_file_id: string | null;
  pdf_file_id: string | null;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  review_comments: string | null;
  created_at: string;
};

export type Sla = {
  running?: boolean;
  start_at?: string;
  due_at?: string;
  business_days?: number;
  day?: number;
  days_left?: number;
  breached?: boolean;
  met?: boolean;
  alerts?: number[];
};

export type Proposal = {
  id: string;
  opportunity_id: string;
  title: string;
  current_version: number;
  status: "draft" | "in_review" | "approved" | "sent" | "accepted" | "rejected";
  sla_start_at: string | null;
  sla_due_at: string | null;
  sla_alerts: number[];
  sla_breached: boolean;
  sent_at: string | null;
  decided_at: string | null;
  sla: Sla;
  versions: ProposalVersion[];
};

export type Workspace = {
  opportunity: {
    id: string;
    title: string;
    stage: string;
    value: number | null;
    currency: string;
    source: string;
    owner_id: string | null;
    owner_name: string | null;
    confidential: boolean;
    account_id: string | null;
  };
  account: { id: string; name: string; website: string | null; city: string | null; confidential: boolean } | null;
  contact: { id: string; name: string; designation: string | null; email: string | null; phone: string | null } | null;
  inquiries: Inquiry[];
  meetings: Meeting[];
  ndas: Nda[];
  proposal: Proposal | null;
  can_write: boolean;
  can_approve: boolean;
};

export type Holiday = { id: string; date: string; name: string };
export type TemplateInfo = { kind: "nda" | "proposal"; custom: boolean; file_id: string | null; filename: string | null };

export function channelLabel(value: string): string {
  return INQUIRY_CHANNELS.find((c) => c.value === value)?.label ?? value;
}

// AI step states shared by briefs, transcripts, notes and proposal drafts.
export function aiStepLabel(status: string): { label: string; variant: "secondary" | "ai" | "success" | "warning" | "destructive" } {
  switch (status) {
    case "pending":
    case "running":
      return { label: status === "pending" ? "Queued" : "Working…", variant: "ai" };
    case "done":
      return { label: "Ready", variant: "success" };
    case "waiting_quota":
      return { label: "Waiting for AI quota", variant: "warning" };
    case "ai_unavailable":
      return { label: "AI not configured", variant: "warning" };
    case "needs_review":
      return { label: "Needs review", variant: "warning" };
    case "failed":
      return { label: "Failed", variant: "destructive" };
    case "none":
      return { label: "Not started", variant: "secondary" };
    default:
      return { label: status.replace(/_/g, " "), variant: "secondary" };
  }
}

// SLA timer text (AA-08): business day N of 5, days left, met or breached.
export function slaSummary(sla: Sla | undefined | null): { text: string; tone: "muted" | "ok" | "warn" | "bad" } {
  if (!sla || !sla.due_at) return { text: "Starts when the discovery call is marked as held", tone: "muted" };
  const total = sla.business_days ?? 5;
  if (sla.met) return { text: "Sent within the SLA", tone: "ok" };
  if (sla.breached) return { text: sla.running ? "SLA breached: not sent yet" : "Sent after the SLA", tone: "bad" };
  if (!sla.running) return { text: "SLA stopped", tone: "muted" };
  const day = sla.day ?? 0;
  const left = sla.days_left ?? Math.max(0, total - day);
  const text = `Business day ${day} of ${total} · ${left} day${left === 1 ? "" : "s"} left`;
  return { text, tone: day >= 3 ? "warn" : "ok" };
}

// What the current user may do with the current version (AA-07). Mirrors the backend rules.
export function versionActions(
  proposal: Proposal,
  version: ProposalVersion | undefined,
  perms: { canWrite: boolean; canApprove: boolean },
): { edit: boolean; submit: boolean; decide: boolean; newVersion: boolean; markSent: boolean; outcome: boolean } {
  const closed = ["sent", "accepted", "rejected"].includes(proposal.status);
  const busy = version ? ["pending", "running"].includes(version.ai_status) : false;
  return {
    edit: perms.canWrite && !!version && version.status === "draft" && !closed && !busy,
    submit: perms.canWrite && !!version && version.status === "draft" && !closed && !busy,
    decide: perms.canApprove && !!version && version.status === "in_review",
    newVersion: perms.canWrite && !closed && (!version || version.status !== "in_review"),
    markSent: perms.canWrite && proposal.status === "approved" && version?.status === "approved",
    outcome: perms.canWrite && proposal.status === "sent",
  };
}

// Editing lists as text: one item per line.
export function linesToList(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}

export function listToLines(list: string[] | undefined): string {
  return (list ?? []).join("\n");
}

// Work breakdown as "Phase | Task | Role | Hours" lines.
export function workToLines(items: WorkItem[] | undefined): string {
  return (items ?? []).map((w) => `${w.phase} | ${w.task} | ${w.role} | ${w.hours}`).join("\n");
}

export function linesToWork(text: string): { items: WorkItem[]; errors: number[] } {
  const items: WorkItem[] = [];
  const errors: number[] = [];
  linesToList(text).forEach((line, i) => {
    const parts = line.split("|").map((p) => p.trim());
    const hours = Number(parts[3]);
    if (parts.length !== 4 || !parts[2] || !Number.isFinite(hours) || hours < 0) {
      errors.push(i + 1);
      return;
    }
    items.push({ phase: parts[0] ?? "", task: parts[1] ?? "", role: parts[2], hours });
  });
  return { items, errors };
}

export function timelineToLines(items: ProposalContent["timeline"] | undefined): string {
  return (items ?? []).map((t) => `${t.phase} | ${t.weeks}`).join("\n");
}

export function linesToTimeline(text: string): ProposalContent["timeline"] {
  return linesToList(text)
    .map((line) => {
      const [phase = "", weeks] = line.split("|").map((p) => p.trim());
      return { phase, weeks: Number(weeks) || 0 };
    })
    .filter((t) => t.phase);
}

export function teamToLines(items: ProposalContent["team"] | undefined): string {
  return (items ?? []).map((t) => (t.responsibility ? `${t.role} | ${t.responsibility}` : t.role)).join("\n");
}

export function linesToTeam(text: string): ProposalContent["team"] {
  return linesToList(text).map((line) => {
    const [role = "", ...rest] = line.split("|").map((p) => p.trim());
    return { role, responsibility: rest.join(" | ") };
  });
}

export function formatAmount(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("en-PK", { maximumFractionDigits: 0 }).format(value);
}

export function fileUrl(fileId: string): string {
  return `/api/v1/files/${fileId}`;
}
