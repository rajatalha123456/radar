// Pilot support (docs/NEXT-STEPS.md): feedback (ENG-03), usage report (ENG-04),
// speed to lead (ENG-05), test alerts (ENG-06) and mail checks (ENG-02).

export type FeedbackStatus = "new" | "triaged" | "fixed" | "wont_fix";

export const FEEDBACK_STATUSES: { value: FeedbackStatus; label: string }[] = [
  { value: "new", label: "New" },
  { value: "triaged", label: "Triaged" },
  { value: "fixed", label: "Fixed" },
  { value: "wont_fix", label: "Won't fix" },
];

export type Feedback = {
  id: string;
  kind: "problem" | "suggestion";
  page_url: string;
  text: string;
  screenshot_file_id: string | null;
  user_agent: string | null;
  status: FeedbackStatus;
  admin_note: string | null;
  user_name: string | null;
  user_email: string | null;
  created_at: string;
  updated_at: string;
};

export type FeedbackPage = {
  items: Feedback[];
  total: number;
  page: number;
  page_size: number;
  counts: Record<FeedbackStatus, number>;
};

export const USAGE_METRICS = [
  { key: "logins", label: "Logins" },
  { key: "active_days", label: "Active days" },
  { key: "screens", label: "Screens used" },
  { key: "tenders_reviewed", label: "Tenders reviewed" },
  { key: "decisions", label: "Go/No-Go decisions" },
  { key: "inquiries_handled", label: "Inquiries handled" },
  { key: "ai_corrections", label: "AI corrections" },
] as const;
export type UsageMetric = (typeof USAGE_METRICS)[number]["key"];

export type UsageTotals = Record<UsageMetric, number>;
export type UsageUser = {
  user_id: string;
  name: string;
  email: string;
  roles: string[];
  is_active: boolean;
  weeks: ({ week: string } & UsageTotals)[];
  totals: UsageTotals;
};
export type UsageReport = {
  weeks: string[];
  speed_to_lead: { inquiries: number; contacted: number; median_minutes: number | null; within_hour: number };
  users: UsageUser[];
  screens: { path: string; views: number; users: number }[];
};

export type TestAlertResult = { channel: string; ok: boolean; message: string };

export type SmtpStatus = {
  configured: boolean;
  host: string | null;
  port: number;
  security: "ssl" | "starttls" | "none";
  sender: string;
  username_set: boolean;
  password_set: boolean;
  alerts_per_hour: number;
  sent_last_hour: number;
  waiting: number;
  last_failure: { at: string; error: string } | null;
};

/** "2 h 05 min", "35 min", "3 d 4 h": how long the lead waited (or has been waiting). */
export function formatElapsed(minutes: number): string {
  const m = Math.max(0, Math.round(minutes));
  if (m < 60) return `${m} min`;
  if (m < 60 * 24) return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
  return `${Math.floor(m / 1440)} d ${Math.floor((m % 1440) / 60)} h`;
}

/** Speed to lead for one inquiry: time to first contact, or the time waited so far. */
export function leadElapsed(
  receivedAt: string,
  firstContactAt: string | null,
  now: Date = new Date(),
): { minutes: number; contacted: boolean } {
  const end = firstContactAt ? new Date(firstContactAt) : now;
  return { minutes: (end.getTime() - new Date(receivedAt).getTime()) / 60000, contacted: firstContactAt !== null };
}

/** The slow-lead threshold: an inquiry uncontacted for more than an hour is flagged. */
export const SLOW_LEAD_MINUTES = 60;
