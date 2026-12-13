// Analytics (AN-01) types and helpers, and CSV export links (AN-03).
import { buildUrl, type Query } from "@/lib/api";

export type Money = { currency: string; value: string };

export type Overview = {
  period: { start: string; end: string };
  generated_at: string;
  tenders: {
    found: number;
    relevant: number;
    submitted: number;
    won: number;
    lost: number;
    win_rate: number | null;
    relevant_threshold: number;
    by_stage: { stage: string; count: number }[];
    by_source: { source: string; found: number; relevant: number }[];
    by_week: { week: string; found: number; relevant: number }[];
  };
  pipeline: {
    open_count: number;
    open_value: Money[];
    by_stage: { stage: string; currency: string; count: number; value: string }[];
    by_source: { source: string; currency: string; count: number; value: string }[];
    created: number;
    won: number;
    lost: number;
    win_rate: number | null;
    won_value: Money[];
  };
  proposals: {
    sent: number;
    on_time: number;
    late: number;
    no_sla: number;
    on_time_rate: number | null;
    overdue_now: number;
  };
  regulatory: {
    total: number;
    by_score: { band: string; count: number }[];
    by_regulator: { regulator: string; count: number; high: number }[];
  };
  outreach: {
    sent: number;
    simulated: number;
    failed: number;
    replies: number;
    reply_rate: number | null;
    interested: number;
    bounces: number;
    replies_by_category: { category: string; count: number }[];
    demos: { booked: number; held: number; trial: number; converted: number };
  };
};

export const RANGES = [
  { key: "30", label: "30 days", days: 30 },
  { key: "90", label: "90 days", days: 90 },
  { key: "365", label: "12 months", days: 365 },
] as const;

const PKT_OFFSET_MS = 5 * 60 * 60 * 1000; // Pakistan: UTC+5, no daylight saving

/** Today's date in Pakistan as YYYY-MM-DD, whatever the browser's time zone. */
export function todayPkt(now: Date = new Date()): string {
  return new Date(now.getTime() + PKT_OFFSET_MS).toISOString().slice(0, 10);
}

export function addDays(day: string, days: number): string {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** A period of `days` days ending today (both ends included), as the API expects. */
export function periodFor(days: number, now: Date = new Date()): { start: string; end: string } {
  const end = todayPkt(now);
  return { start: addDays(end, -(days - 1)), end };
}

export function pct(rate: number | null | undefined): string {
  return rate === null || rate === undefined ? "–" : `${Math.round(rate * 100)}%`;
}

/** Compact money for tiles: PKR 12.5M, USD 20K. Full figures are in the table view. */
export function compactMoney(m: Money): string {
  const n = Number(m.value);
  const fmt = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
  return `${m.currency} ${fmt.format(n)}`;
}

export function fullMoney(currency: string, value: string): string {
  return `${currency} ${Number(value).toLocaleString("en", { maximumFractionDigits: 0 })}`;
}

/** Bar length in percent of the largest value; a non-zero value stays visible (>= 1%). */
export function barWidth(value: number, max: number): number {
  if (max <= 0 || value <= 0) return 0;
  return Math.max(1, (value / max) * 100);
}

export function label(key: string): string {
  const text = key.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Money rows of one currency, for charts that must never add PKR and USD together. */
export function byCurrency<T extends { currency: string }>(rows: T[]): Record<string, T[]> {
  const out: Record<string, T[]> = {};
  for (const row of rows) (out[row.currency] ??= []).push(row);
  return out;
}

/** Link to a CSV export: a list (same filters as its screen) or an `analytics_*` chart. */
export function csvUrl(entity: string, query?: Query): string {
  return buildUrl(`/export/${entity}.csv`, query);
}
