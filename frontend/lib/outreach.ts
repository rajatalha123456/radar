// Product Lane (PL-01..PL-07) and Content Studio (CS-01..CS-03) types and pure helpers.

export type Icp = { sectors: string[]; account_types: string[]; cities: string[]; keywords: string[]; notes: string };

export type Product = { id: string; title: string; summary: string; sectors: string[]; icp: Icp; lead_count: number };

export type DemoEvent = { status: string; at: string; by_name?: string; note?: string | null };

export type Lead = {
  id: string;
  product_kb_id: string | null;
  product_title: string | null;
  account_id: string;
  account_name: string;
  website: string | null;
  contact_id: string | null;
  contact_name: string | null;
  contact_email: string | null;
  fit_score: number | null;
  status: string;
  source: string;
  notes: string | null;
  enrichment: { description?: string; emails?: string[]; phones?: string[]; pages?: string[] } | null;
  enriched_at: string | null;
  demo_status: string;
  demo_history: DemoEvent[];
  enrollment_status: string | null;
  created_at: string;
};

export type Step = { step_no?: number; delay_days: number; subject_template: string; body_template: string };

export type Sequence = {
  id: string;
  name: string;
  product_kb_id: string | null;
  product_title: string | null;
  status: "draft" | "approved" | "paused";
  personalize: boolean;
  notes: string | null;
  owner_name: string | null;
  submitted_at: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  steps: Step[];
  enrollment_counts: Record<string, number>;
  messages_sent: number;
  created_at: string;
};

export type Enrollment = {
  id: string;
  contact_name: string;
  contact_email: string | null;
  account_name: string | null;
  mailbox_email: string | null;
  current_step: number;
  status: string;
  next_send_at: string | null;
  stop_reason: string | null;
};

export type Message = {
  id: string;
  enrollment_id: string | null;
  sequence_name: string | null;
  contact_name: string | null;
  account_id: string | null;
  account_name: string | null;
  direction: "in" | "out";
  step_no: number | null;
  to_email: string | null;
  from_email: string | null;
  subject: string;
  body: string;
  status: string;
  error: string | null;
  sent_at: string | null;
  is_bounce: boolean;
  reply_category: string | null;
  reply_confidence: number | null;
  suggested_reply: string | null;
  ai_status: string;
  ai_error: string | null;
  category_set_by: string | null;
  opportunity_id: string | null;
};

export type Suppression = { id: string; email: string | null; domain: string | null; reason: string; note: string | null; added_at: string };

export type OutreachStatus = {
  sending_enabled: boolean;
  window: { start: string; end: string; working_days: number[]; open_now: boolean; next_open: string };
  mailboxes: { id: string; email: string; daily_limit: number; sent_today: number; has_imap: boolean }[];
};

export type ContentItem = {
  id: string;
  type: "linkedin" | "newsletter" | "advisory";
  source_type: string;
  source_id: string | null;
  title: string;
  brief: string | null;
  body: string;
  status: "idea" | "draft" | "approved" | "published";
  planned_for: string | null;
  published_at: string | null;
  published_url: string | null;
  owner_name: string | null;
  approved_by_name: string | null;
  ai_status: string;
  ai_error: string | null;
  updated_at: string;
};

export const REPLY_CATEGORIES = [
  { value: "interested", label: "Interested", variant: "success" },
  { value: "not_now", label: "Not now", variant: "warning" },
  { value: "wrong_person", label: "Wrong person", variant: "secondary" },
  { value: "unsubscribe", label: "Unsubscribe", variant: "destructive" },
  { value: "out_of_office", label: "Out of office", variant: "secondary" },
  { value: "other", label: "Other", variant: "outline" },
] as const;

export type BadgeVariant = "default" | "secondary" | "success" | "warning" | "destructive" | "outline" | "ai";

export function categoryInfo(value: string | null): { label: string; variant: BadgeVariant } {
  const found = REPLY_CATEGORIES.find((c) => c.value === value);
  return found ? { label: found.label, variant: found.variant } : { label: "Not classified", variant: "ai" };
}

export const DEMO_STEPS = ["none", "booked", "held", "trial", "converted"] as const;
export const DEMO_LABELS: Record<string, string> = {
  none: "No demo",
  booked: "Demo booked",
  held: "Demo held",
  trial: "Trial started",
  converted: "Converted",
  no_show: "No-show",
  lost: "Lost",
};

/** PL-07: a demo only moves forward; no-show and lost may be set at any time before converted. */
export function nextDemoOptions(current: string): string[] {
  if (current === "converted" || current === "lost") return [];
  const i = DEMO_STEPS.indexOf(current as (typeof DEMO_STEPS)[number]);
  const forward = i >= 0 ? DEMO_STEPS.slice(i + 1) : ["booked"];
  return [...forward, ...(current === "no_show" ? [] : ["no_show"]), "lost"].filter((s) => s !== current);
}

export const TEMPLATE_VARS = ["first_name", "name", "company", "product", "sender_name", "first_line"] as const;
const VAR = /\{\{\s*([a-zA-Z_]+)\s*\}\}/g;

export function templateErrors(text: string): string[] {
  const bad = new Set<string>();
  for (const m of text.matchAll(VAR)) {
    const name = m[1] ?? "";
    if (!(TEMPLATE_VARS as readonly string[]).includes(name)) bad.add(name);
  }
  return [...bad].sort();
}

/** Same rules as the backend renderer: unknown variables become empty, no blank gaps. */
export function renderTemplate(text: string, ctx: Partial<Record<string, string>>): string {
  return text
    .replace(VAR, (_, name: string) => ctx[name] ?? "")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export function sequenceBadge(status: string): { label: string; variant: BadgeVariant } {
  if (status === "approved") return { label: "Approved", variant: "success" };
  if (status === "paused") return { label: "Paused", variant: "warning" };
  return { label: "Draft: not sending", variant: "secondary" };
}

export function messageStatusLabel(m: Pick<Message, "status" | "direction" | "is_bounce">): string {
  if (m.is_bounce) return "Bounce";
  if (m.direction === "in") return "Reply";
  if (m.status === "simulated") return "Simulated (not sent)";
  if (m.status === "failed") return "Failed";
  return "Sent";
}

export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function windowSummary(w: OutreachStatus["window"]): string {
  const days = [...w.working_days].sort((a, b) => a - b).map((d) => WEEKDAYS[d] ?? "?");
  return `${w.start}–${w.end} PKT, ${days.join(", ")}`;
}

// ------------------------------------------------------------------ content (CS-01..CS-03)
export const CONTENT_TYPES = [
  { value: "linkedin", label: "LinkedIn post" },
  { value: "newsletter", label: "Newsletter item" },
  { value: "advisory", label: "Client advisory" },
] as const;

export const CONTENT_STATUSES = ["idea", "draft", "approved", "published"] as const;

export function contentTypeLabel(value: string): string {
  return CONTENT_TYPES.find((t) => t.value === value)?.label ?? value;
}

/** Which buttons a person sees for a content item. Copy is offered only for approved text. */
export function contentActions(
  item: Pick<ContentItem, "status" | "body" | "source_type" | "brief">,
  canWrite: boolean,
  canApprove: boolean,
): { generate: boolean; submit: boolean; approve: boolean; publish: boolean; copy: boolean } {
  const hasText = item.body.trim().length > 0;
  const canGenerate = item.source_type !== "manual" || (item.brief ?? "").trim().length > 0;
  return {
    generate: canWrite && (item.status === "idea" || item.status === "draft") && canGenerate,
    submit: canWrite && item.status === "draft" && hasText,
    approve: canApprove && item.status === "draft" && hasText,
    publish: canWrite && item.status === "approved",
    copy: item.status === "approved" || item.status === "published",
  };
}

/** Monday-first weeks covering `days` from `start` (ISO dates), for the calendar grid. */
export function calendarWeeks(start: string, weeks = 6): string[][] {
  const first = new Date(`${start}T00:00:00Z`);
  const shift = (first.getUTCDay() + 6) % 7; // 0 = Monday
  first.setUTCDate(first.getUTCDate() - shift);
  const out: string[][] = [];
  for (let w = 0; w < weeks; w++) {
    const row: string[] = [];
    for (let d = 0; d < 7; d++) {
      const day = new Date(first);
      day.setUTCDate(first.getUTCDate() + w * 7 + d);
      row.push(day.toISOString().slice(0, 10));
    }
    out.push(row);
  }
  return out;
}
