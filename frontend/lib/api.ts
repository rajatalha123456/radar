// Typed client for the backend REST API (/api/v1). The frontend uses only this API (Section 10).

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);
export const CSRF_COOKIE = "ndr_csrf";

export function readCookie(name: string, cookieString?: string): string | undefined {
  const source = cookieString ?? (typeof document === "undefined" ? "" : document.cookie);
  for (const part of source.split(";")) {
    const [k, ...rest] = part.trim().split("=");
    if (k === name) return decodeURIComponent(rest.join("="));
  }
  return undefined;
}

export async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as {
      error?: { code?: string; message?: string; details?: Record<string, unknown> };
    };
    if (body.error) {
      return new ApiError(
        res.status,
        body.error.code ?? "error",
        body.error.message ?? res.statusText,
        body.error.details ?? {},
      );
    }
  } catch {
    // not JSON
  }
  return new ApiError(res.status, "http_error", res.statusText || `HTTP ${res.status}`);
}

export type Query = Record<string, string | number | boolean | undefined | null | string[]>;

export function buildUrl(path: string, query?: Query): string {
  const url = `/api/v1${path}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((v) => params.append(key, v));
    else params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${url}?${qs}` : url;
}

export async function api<T>(
  path: string,
  options: { method?: string; body?: unknown; query?: Query; form?: FormData } = {},
): Promise<T> {
  const method = options.method ?? (options.body || options.form ? "POST" : "GET");
  const headers: Record<string, string> = { Accept: "application/json" };
  if (UNSAFE.has(method)) {
    const csrf = readCookie(CSRF_COOKIE);
    if (csrf) headers["X-CSRF-Token"] = csrf;
  }
  let body: BodyInit | undefined;
  if (options.form) {
    body = options.form;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  const res = await fetch(buildUrl(path, options.query), {
    method,
    headers,
    body,
    credentials: "same-origin",
  });
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

// ------------------------------------------------------------------ types
export type Page<T> = { items: T[]; total: number; page: number; page_size: number };

export type Me = {
  id: string;
  email: string;
  name: string;
  roles: string[];
  is_active: boolean;
  totp_enabled: boolean;
  /** The first login after an Admin set the password: the user must choose a new one first. */
  must_change_password?: boolean;
  notification_prefs: { telegram_chat_id?: string; events?: Record<string, string[]> };
  booking_url?: string | null;
  permissions: Record<string, string[]>;
};

export type User = Omit<Me, "permissions"> & { last_login_at: string | null; created_at: string };

export type KBItem = {
  id: string;
  type: string;
  title: string;
  body: string;
  sectors: string[];
  technologies: string[];
  keywords: string[];
  attributes: Record<string, unknown>;
  is_nda: boolean;
  file_id: string | null;
  issue_date: string | null;
  expiry_date: string | null;
  embedding_status: string;
  tags: string[];
  updated_at: string;
};

export type SearchHit = {
  chunk_id: string;
  item_id: string;
  title: string;
  type: string;
  sectors: string[];
  text: string;
  score: number;
};

export type JobRun = {
  id: string;
  job_name: string;
  status: string;
  trigger: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  items_found: number;
  items_new: number;
  error: string | null;
  created_at: string;
};

export type Job = {
  name: string;
  description: string;
  schedule: string | null;
  queue: string;
  last_run: JobRun | null;
  failed_runs: number;
};

export type Notification = {
  id: string;
  type: string;
  title: string;
  body: string;
  link: string | null;
  channel: string;
  status: string;
  error: string | null;
  read_at: string | null;
  created_at: string;
};

export type AuditEntry = {
  id: string;
  user_id: string | null;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  ip: string | null;
  at: string;
};
