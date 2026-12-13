// Regulatory Watch (RW-02..RW-07) types. Mirrors backend app/schemas/regulatory.py.

import type { SectorTag } from "@/lib/sectors";

export type Deadline = { date: string; description: string };

export type RegulatoryListItem = {
  id: string;
  regulator: string;
  ref_no: string | null;
  title: string;
  url: string | null;
  published_at: string | null;
  summary: string | null;
  affected_entity_types: string[];
  opportunity_score: number | null;
  ai_status: string;
  status: "new" | "reviewed" | "actioned" | "dismissed";
  sectors: string[];
  deadlines: Deadline[];
  created_at: string;
};

export type Impact = {
  account_id: string;
  account_name: string;
  owner_id: string | null;
  task_id: string | null;
  task_status: string | null;
  matched_by: string;
};

export type Offer = { kb_id: string; offer: string; why: string };

export type RegulatoryItem = RegulatoryListItem & {
  source_id: string | null;
  file_id: string | null;
  raw_text: string;
  matched_kb_ids: string[];
  ai_details: {
    reason?: string;
    what_changed?: string[];
    matching_offers?: Offer[];
    dropped_citations?: string[];
    dropped_account_types?: string[];
    account_types_from_source?: boolean;
    confidence?: number;
  };
  ai_error: string | null;
  ai_fields: string[];
  corrected_fields: string[];
  advisory_draft: string | null;
  linkedin_draft: string | null;
  linked_at: string | null;
  tasks_created_at: string | null;
  origin: string;
  sector_tags: SectorTag[];
  impacts: Impact[];
};

export type CalendarEntry = {
  date: string;
  description: string;
  item_id: string;
  regulator: string;
  title: string;
  opportunity_score: number | null;
};

export const REG_STATUSES = ["new", "reviewed", "actioned", "dismissed"] as const;

/** Calendar entries grouped by month ("2027-01") in date order. */
export function groupByMonth(entries: CalendarEntry[]): [string, CalendarEntry[]][] {
  const groups = new Map<string, CalendarEntry[]>();
  for (const e of [...entries].sort((a, b) => a.date.localeCompare(b.date))) {
    const key = e.date.slice(0, 7);
    groups.set(key, [...(groups.get(key) ?? []), e]);
  }
  return [...groups.entries()];
}

export function monthLabel(key: string): string {
  const y = Number(key.slice(0, 4));
  const m = Number(key.slice(5, 7));
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
}
