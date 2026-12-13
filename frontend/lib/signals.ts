// Private-sector signals (SG-01..SG-07) and KB coverage (SEC-05) types.
// Mirrors backend app/schemas/signals.py.

export const SIGNAL_TYPES = [
  { value: "hiring", label: "Hiring" },
  { value: "website", label: "Website" },
  { value: "growth", label: "Growth" },
  { value: "directory", label: "Directory" },
  { value: "news", label: "News" },
  { value: "manual", label: "Added by hand" },
] as const;

export const SIGNAL_STATUSES = [
  { value: "new", label: "Open" },
  { value: "actioned", label: "Actioned" },
  { value: "dismissed", label: "Dismissed" },
  { value: "all", label: "All" },
] as const;

export type Signal = {
  id: string;
  signal_type: string;
  title: string | null;
  url: string | null;
  company_name: string | null;
  account_id: string | null;
  account_name: string | null;
  city: string | null;
  published_at: string | null;
  created_at: string;
  likely_need: string | null;
  opportunity_score: number | null;
  reason: string | null;
  opening_line: string | null;
  status: "new" | "actioned" | "dismissed";
  ai_status: string;
  source_name: string | null;
  sectors: string[];
};

export type SignalDetail = Signal & {
  raw_text: string;
  origin: string;
  ai_error: string | null;
  ai_details: { matched_capabilities?: string[]; confidence?: number };
  dismiss_reason: string | null;
  actioned_at: string | null;
  opportunity_id: string | null;
  alerted_at: string | null;
};

export type ProductOption = { id: string; title: string };

export type WebsiteCheck = {
  url?: string;
  reachable?: boolean | null;
  https?: boolean;
  load_ms?: number | null;
  viewport?: boolean;
  last_updated_year?: number | null;
  technologies?: string[];
  issues?: string[];
  skipped?: string;
  error?: string;
  checked_at?: string;
};

export type CoverageRow = {
  slug: string;
  name: string;
  capabilities: number;
  case_studies: number;
  products: number;
  warnings: string[];
};

export type CoverageReport = { sectors: CoverageRow[]; with_warnings: number };

const ISSUES: Record<string, string> = {
  no_https: "No HTTPS",
  tls_error: "Certificate error",
  slow: "Slow to load",
  not_mobile: "Not mobile friendly",
  stale: "Not updated recently",
  outdated_tech: "Outdated technology",
};

export function issueLabel(issue: string): string {
  return ISSUES[issue] ?? issue;
}

export function signalTypeLabel(type: string): string {
  return SIGNAL_TYPES.find((t) => t.value === type)?.label ?? type;
}

/** One line on the outcome of a website check. */
export function websiteSummary(check: WebsiteCheck | null | undefined): string {
  if (!check) return "Not checked yet.";
  if (check.skipped === "robots") return "Not checked: the site asks crawlers not to read it.";
  if (check.reachable === false && !check.issues?.length) return "The site could not be reached.";
  if (!check.issues?.length) return "No problems found.";
  return check.issues.map(issueLabel).join(", ");
}
