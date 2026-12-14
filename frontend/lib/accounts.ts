// Account Map (Phase 2) types and pure helpers. Mirrors backend app/schemas/accounts.py.

import type { WebsiteCheck } from "@/lib/signals";
import type { TenderListItem } from "@/lib/tenders";

export type Account = {
  id: string;
  name: string;
  type: string;
  type_name: string;
  account_type_id: string | null;
  sectors: string[];
  regulator: string | null;
  city: string | null;
  country: string;
  website: string | null;
  tier: string | null;
  status: string;
  owner_id: string | null;
  warmth_score: number | null;
  origin: string;
  confidential: boolean;
  tags: string[];
  open_opportunities: number;
  contact_count: number;
  created_at: string;
  updated_at: string;
};

export type Signal = {
  id: string;
  account_id: string;
  signal_type: string;
  ref_type: string | null;
  ref_id: string | null;
  summary: string;
  score: number | null;
  created_at: string;
};

export type NextBestAction = {
  action: string;
  reason: string | null;
  channel: string | null;
  due_in_days: number | null;
  confidence: number | null;
};

export type AccountDetail = Account & {
  notes: string | null;
  parent_account_id: string | null;
  next_best_action: NextBestAction | null;
  next_best_action_at: string | null;
  /** The latest failed or waiting suggestion run, newer than the stored suggestion (AM-08). */
  next_best_action_problem: { status: string; error: string | null; at: string } | null;
  signals: Signal[];
  tenders: TenderListItem[];
  website_check: WebsiteCheck | null;
  website_checked_at: string | null;
};

export type Contact = {
  id: string;
  account_id: string | null;
  account_name: string | null;
  name: string;
  designation: string | null;
  buying_role: string | null;
  email: string | null;
  phone: string | null;
  data_source: string;
  consent_status: string;
  do_not_contact: boolean;
  notes: string | null;
  owner_id: string | null;
  created_at: string;
};

export type TimelineItem = {
  id: string;
  kind: "interaction" | "signal";
  type: string;
  direction: "in" | "out" | null;
  title: string;
  body: string;
  occurred_at: string;
  contact_id: string | null;
  contact_name: string | null;
  score: number | null;
  link: string | null;
};

export type Opportunity = {
  id: string;
  account_id: string;
  account_name: string | null;
  primary_contact_id: string | null;
  title: string;
  stage: string;
  value: string | null;
  currency: "PKR" | "USD";
  probability: number | null;
  expected_close: string | null;
  source: string | null;
  products: string[];
  lost_reason: string | null;
  position: number;
  owner_id: string | null;
  sectors: string[];
  created_at: string;
};

export type StageTotal = { count: number; PKR: string; USD: string; weighted_PKR: string; weighted_USD: string };
export type Pipeline = { items: Opportunity[]; totals: Record<string, StageTotal> };

export type Task = {
  id: string;
  title: string;
  description: string | null;
  due_at: string | null;
  priority: "low" | "normal" | "high";
  status: "open" | "done" | "cancelled";
  assignee_id: string | null;
  entity_type: string | null;
  entity_id: string | null;
  entity_label: string | null;
  entity_link: string | null;
  overdue: boolean;
  completed_at: string | null;
  created_at: string;
};

export type Warmth = { score: number | null; components: Record<string, number> };

export type ImportReport = {
  created: number;
  updated: number;
  skipped: number;
  errors: { line: number; error: string }[];
  possible_duplicates: { line: number; name: string; similar_to: string; id: string; similar_id: string }[];
};

export type DuplicatePair = {
  a: { id: string; name: string };
  b: { id: string; name: string };
  reason: string;
  score: number;
};

// ------------------------------------------------------------------ labels (AM-03, AM-05)
export const OPP_STAGES = [
  { value: "lead", label: "Lead" },
  { value: "discovery_call", label: "Discovery call" },
  { value: "nda_signed", label: "NDA signed" },
  { value: "proposal", label: "Proposal" },
  { value: "negotiation", label: "Negotiation" },
  { value: "won", label: "Won" },
  { value: "lost", label: "Lost" },
] as const;

export const OPP_SOURCES = ["inbound", "tender", "regulatory", "referral", "outreach", "event"] as const;
export const BUYING_ROLES = ["decision_maker", "influencer", "user", "gatekeeper"] as const;
export const CONSENT = ["unknown", "business_contact", "opted_in", "opted_out"] as const;
export const INTERACTION_TYPES = ["call", "meeting", "email", "event", "note"] as const;
export const ACCOUNT_STATUSES = ["prospect", "active_client", "past_client", "partner", "inactive"] as const;

export function oppStageLabel(stage: string): string {
  return OPP_STAGES.find((s) => s.value === stage)?.label ?? stage;
}

/** Group opportunities into Kanban columns, ordered by position. */
export function groupByStage(items: Opportunity[]): Record<string, Opportunity[]> {
  const out: Record<string, Opportunity[]> = Object.fromEntries(OPP_STAGES.map((s) => [s.value, []]));
  for (const o of items) (out[o.stage] ??= []).push(o);
  for (const list of Object.values(out)) list.sort((a, b) => a.position - b.position);
  return out;
}

/**
 * Optimistic Kanban move (AM-11): the card leaves its column and lands in the target column
 * at `index`; positions are renumbered 1..n in the target column.
 */
export function moveCard(items: Opportunity[], id: string, stage: string, index: number): Opportunity[] {
  const card = items.find((o) => o.id === id);
  if (!card) return items;
  const rest = items.filter((o) => o.id !== id);
  const column = rest.filter((o) => o.stage === stage).sort((a, b) => a.position - b.position);
  const at = Math.max(0, Math.min(index, column.length));
  column.splice(at, 0, { ...card, stage });
  const renumbered = new Map(column.map((o, i) => [o.id, { ...o, position: i + 1 }]));
  return [...rest.filter((o) => o.stage !== stage), ...renumbered.values()];
}

/** Warmth colour: 60+ warm, 30-59 lukewarm, below 30 cold. */
export function warmthVariant(score: number | null | undefined): "success" | "warning" | "secondary" | "outline" {
  if (score === null || score === undefined) return "outline";
  if (score >= 60) return "success";
  if (score >= 30) return "warning";
  return "secondary";
}

// ------------------------------------------------------------------ people pickers
export type Person = { id: string; name: string; email: string };

export function personName(id: string | null | undefined, people: Person[] = []): string {
  if (!id) return "—";
  return people.find((p) => p.id === id)?.name ?? "Unknown user";
}

export function formatOppValue(o: Pick<Opportunity, "value" | "currency">): string {
  if (o.value === null || o.value === "") return "—";
  const n = Number(o.value);
  return `${o.currency} ${new Intl.NumberFormat("en-PK", { maximumFractionDigits: 0 }).format(n)}`;
}

/** Datetime-local input value (browser time) -> ISO string, or null. */
export function localToIso(value: string): string | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}
