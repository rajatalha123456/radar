// Tender Radar (Phase 1) types and pure helpers. Mirrors backend app/schemas/tenders.py.

import type { Query } from "@/lib/api";
import type { SectorTag } from "@/lib/sectors";

export type TenderListItem = {
  id: string;
  title: string;
  agency_name: string | null;
  account_id: string | null;
  external_ref: string | null;
  origin: string;
  sectors: string[];
  category: string | null;
  published_at: string | null;
  closing_at: string | null;
  score: number | null;
  is_it_related: boolean | null;
  ai_status: string;
  stage: string;
  owner_id: string | null;
  created_at: string;
  days_left: number | null;
};

export type TenderFile = {
  id: string;
  file_id: string;
  kind: string;
  source_url: string | null;
  name: string;
  mime_type: string;
  size: number;
  ocr_used: boolean;
  created_at: string;
};

export type GoNoGoCriterion = {
  criterion: string;
  status: "met" | "not_met" | "unclear";
  evidence: string;
  kb_ids: string[];
};

export type GoNoGo = {
  criteria?: GoNoGoCriterion[];
  missing_documents?: string[];
  expiring_documents?: string[];
  suggestion?: "go" | "no_go" | "needs_more_information";
  reason?: string;
  confidence?: number;
};

export type Award = {
  winner_name: string;
  amount: string | null;
  currency: string;
  awarded_at: string | null;
  notes: string | null;
};

export type Tender = TenderListItem & {
  url: string | null;
  source_id: string | null;
  reference_no: string | null;
  opening_at: string | null;
  tender_fee: string | null;
  bid_security: string | null;
  bid_security_note: string | null;
  /** Titles of the knowledge-base items cited in score_details, by item id. */
  kb_titles: Record<string, string>;
  currency: string;
  method: string | null;
  location: string | null;
  contact: Record<string, string | null>;
  eligibility: string[];
  required_docs: string[];
  description: string | null;
  ai_error: string | null;
  ai_fields: string[];
  sector_tags: SectorTag[];
  corrected_fields: string[];
  filter_reason: string | null;
  score_reason: string | null;
  score_details: {
    category?: string | null;
    matched_capabilities?: string[];
    dropped_citations?: string[];
    risks?: string[];
    confidence?: number | null;
  };
  alerted_at: string | null;
  go_no_go: GoNoGo;
  go_no_go_status: string;
  decision: string | null;
  decision_reason: string | null;
  decided_by: string | null;
  decided_at: string | null;
  raw_text: string;
  files: TenderFile[];
  account_name: string | null;
  source_name: string | null;
  owner_name: string | null;
  award: Award | null;
};

export type TenderEvent = {
  id: string;
  type: string;
  data: Record<string, unknown>;
  created_by: string | null;
  created_at: string;
};

export type ChecklistItem = {
  id: string;
  position: number;
  item: string;
  required: boolean;
  kb_item_id: string | null;
  status: "missing" | "ready" | "not_applicable";
  notes: string | null;
};

export type BoardColumn = { stage: string; total: number; items: TenderListItem[] };

export type TodayTenders = {
  high_score: TenderListItem[];
  deadlines_this_week: TenderListItem[];
  my_open_tenders: number;
};

export type Source = {
  id: string;
  module: string;
  name: string;
  adapter_key: string;
  base_url: string;
  config: Record<string, unknown>;
  schedule_cron: string;
  rate_limit_seconds: number;
  enabled: boolean;
  last_success_at: string | null;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  consecutive_empty_runs: number;
  notes: string | null;
  sectors: string[];
  account_type_slugs: string[];
  health: "ok" | "empty" | "failed" | "never" | "disabled";
};

export type Adapter = { key: string; module: string; name: string; config_help: Record<string, string> };


// ------------------------------------------------------------------ labels
export const STAGES = [
  { value: "new", label: "New" },
  { value: "reviewing", label: "Reviewing" },
  { value: "go_no_go", label: "Go/No-Go" },
  { value: "preparing", label: "Preparing" },
  { value: "submitted", label: "Submitted" },
  { value: "won", label: "Won" },
  { value: "lost", label: "Lost" },
  { value: "cancelled", label: "Cancelled" },
  { value: "not_pursued", label: "Not pursued" },
] as const;

export function stageLabel(stage: string): string {
  return STAGES.find((s) => s.value === stage)?.label ?? stage;
}

export function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  const text = value.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export type BadgeVariant = "default" | "secondary" | "success" | "warning" | "destructive" | "outline" | "ai";

// Score colours (TR-06): 70+ green (alert threshold), 40-69 amber, below 40 grey.
export function scoreVariant(score: number | null | undefined): BadgeVariant {
  if (score === null || score === undefined) return "outline";
  if (score >= 70) return "success";
  if (score >= 40) return "warning";
  return "secondary";
}

export function daysLeftLabel(days: number | null | undefined): { text: string; variant: BadgeVariant } {
  if (days === null || days === undefined) return { text: "no deadline", variant: "outline" };
  if (days < 0) return { text: "closed", variant: "secondary" };
  if (days === 0) return { text: "closes today", variant: "destructive" };
  if (days <= 3) return { text: `${days} day${days === 1 ? "" : "s"} left`, variant: "destructive" };
  if (days <= 7) return { text: `${days} days left`, variant: "warning" };
  return { text: `${days} days left`, variant: "secondary" };
}

export function formatMoney(amount: string | number | null | undefined, currency = "PKR"): string {
  if (amount === null || amount === undefined || amount === "") return "—";
  const n = Number(amount);
  if (Number.isNaN(n)) return String(amount);
  return `${currency} ${new Intl.NumberFormat("en-PK", { maximumFractionDigits: 2 }).format(n)}`;
}

// Describes one timeline event in a sentence.
export function describeEvent(e: TenderEvent): string {
  const d = e.data as Record<string, unknown>;
  switch (e.type) {
    case "created":
      return `Added (${humanize(String(d.origin ?? "crawler"))})`;
    case "stage_change":
      return `Stage ${stageLabel(String(d.from))} → ${stageLabel(String(d.to))}: ${d.reason ?? ""}`.trim();
    case "decision":
      return `Decision: ${d.decision === "go" ? "Go" : "No-Go"}. ${d.reason ?? ""}`.trim();
    case "corrigendum": {
      const fields = Object.keys((d.changes as object | null) ?? {}).map((k) => humanize(k).toLowerCase());
      const note = d.note ? ` (${String(d.note)})` : "";
      return `Corrigendum: ${fields.join(", ") || "details changed"}${note}`;
    }
    case "award":
      return `Award recorded: ${d.winner_name ?? "—"}`;
    case "reminder":
      return `Deadline reminder sent (${d.days_left} days left)`;
    case "ai":
      if (d.score_corrected) {
        const s = d.score_corrected as { old: number | null; new: number };
        return `Score corrected ${s.old ?? "—"} → ${s.new}`;
      }
      return "AI processing updated";
    default:
      return humanize(e.type);
  }
}

// ------------------------------------------------------------------ filters and saved views
export type TenderFilters = {
  q?: string;
  stage?: string[];
  sector?: string;
  min_score?: number;
  it_only?: boolean;
  open_only?: boolean;
  mine?: boolean;
  ai_status?: string;
  sort?: string;
};

export const DEFAULT_FILTERS: TenderFilters = { open_only: true, sort: "-score" };

export function filtersToQuery(f: TenderFilters, page = 1, pageSize = 50): Query {
  return {
    q: f.q?.trim() || undefined,
    stage: f.stage?.length ? f.stage : undefined,
    sector: f.sector || undefined,
    min_score: f.min_score ?? undefined,
    it_only: f.it_only || undefined,
    open_only: f.open_only || undefined,
    mine: f.mine || undefined,
    ai_status: f.ai_status || undefined,
    sort: f.sort || undefined,
    page,
    page_size: pageSize,
  };
}

// Saved views live in the browser (localStorage); see docs/DECISIONS.md.
export type SavedView = { name: string; filters: TenderFilters };
export const VIEWS_KEY = "ndr.tenders.views";

type StorageLike = Pick<Storage, "getItem" | "setItem">;

function storage(): StorageLike | undefined {
  return typeof window === "undefined" ? undefined : window.localStorage;
}

export function loadViews(store: StorageLike | undefined = storage()): SavedView[] {
  try {
    const parsed: unknown = JSON.parse(store?.getItem(VIEWS_KEY) ?? "[]");
    return Array.isArray(parsed)
      ? parsed.filter((v): v is SavedView => !!v && typeof v.name === "string" && typeof v.filters === "object")
      : [];
  } catch {
    return [];
  }
}

export function saveView(
  name: string,
  filters: TenderFilters,
  store: StorageLike | undefined = storage(),
): SavedView[] {
  const views = loadViews(store).filter((v) => v.name !== name);
  const next = [...views, { name, filters }].sort((a, b) => a.name.localeCompare(b.name));
  store?.setItem(VIEWS_KEY, JSON.stringify(next));
  return next;
}

export function deleteView(name: string, store: StorageLike | undefined = storage()): SavedView[] {
  const next = loadViews(store).filter((v) => v.name !== name);
  store?.setItem(VIEWS_KEY, JSON.stringify(next));
  return next;
}

// Converts a <input type="datetime-local"> value (Pakistan time) to ISO with +05:00.
export function pktLocalToIso(value: string): string | undefined {
  if (!value) return undefined;
  return `${value.length === 16 ? `${value}:00` : value}+05:00`;
}

export function fileUrl(fileId: string): string {
  return `/api/v1/files/${fileId}`;
}

// ------------------------------------------------------------------ AI quality report
export type FieldAccuracy = {
  field: string;
  filled: number;
  corrected: number;
  accuracy: number | null;
  filled_reviewed: number;
  corrected_reviewed: number;
  accuracy_reviewed: number | null;
};

export type LatencyStats = { median: number | null; p90: number | null; max: number | null };

export type TenderQualityReport = {
  extraction: {
    tenders: number;
    reviewed: number;
    target: number;
    overall: Omit<FieldAccuracy, "field">;
    fields: FieldAccuracy[];
    recent_corrections: {
      tender_id: string;
      title: string;
      field: string;
      ai_value: unknown;
      corrected_value: unknown;
    }[];
  };
  alerts: {
    count: number;
    target_seconds: number;
    within_target: number;
    crawl_to_alert: LatencyStats;
    published_to_alert: LatencyStats;
    items: {
      tender_id: string;
      title: string;
      origin: string;
      score: number | null;
      published_at: string | null;
      crawled_at: string;
      alerted_at: string;
      crawl_to_alert_seconds: number;
      published_to_alert_seconds: number | null;
      published_date_only: boolean;
    }[];
  };
};

export function formatPercent(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${Math.round(value * 1000) / 10}%`;
}

export function formatLatency(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  if (s < 86_400) return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`;
  return `${Math.floor(s / 86_400)} d ${Math.round((s % 86_400) / 3600)} h`;
}

export function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.join("; ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
