import { AlertCircle, Loader2 } from "lucide-react";

import { aiProblem } from "@/lib/ai-status";
import { ApiError } from "@/lib/api";

/** Clear on-screen message when an AI step failed or waits for quota. Renders nothing otherwise. */
export function AIProblemNote({
  status,
  error,
  className = "text-sm text-muted-foreground",
}: {
  status: string | null | undefined;
  error?: string | null;
  /** Style for a non-AI message (for example "Add call notes first") shown as plain text. */
  className?: string;
}) {
  const p = aiProblem(status, error);
  if (!p) return error ? <p className={className}>{error}</p> : null;
  const showRaw = error && p.detail !== error;
  return (
    <div
      role="status"
      className={`flex items-start gap-2 rounded-md border p-2 text-sm ${p.tone === "warning" ? "border-warning/40 text-warning" : "border-destructive/40 text-destructive"}`}
    >
      <AlertCircle className="mt-0.5 size-4 shrink-0" />
      <div>
        <p className="font-medium">{p.title}</p>
        <p className="text-muted-foreground">{p.detail}</p>
        {showRaw ? (
          <details className="text-xs text-muted-foreground">
            <summary className="cursor-pointer">Technical detail</summary>
            <p className="break-all">{error}</p>
          </details>
        ) : null}
      </div>
    </div>
  );
}

export function ErrorText({ error }: { error: unknown }) {
  if (!error) return null;
  const message = error instanceof ApiError || error instanceof Error ? error.message : String(error);
  return (
    <p role="alert" className="flex items-center gap-2 text-sm text-destructive">
      <AlertCircle className="size-4" /> {message}
    </p>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <p className="flex items-center gap-2 p-4 text-sm text-muted-foreground">
      <Loader2 className="size-4 animate-spin" /> {label}
    </p>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="p-6 text-center text-sm text-muted-foreground">{children}</p>;
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description ? <p className="mt-1 text-sm text-muted-foreground">{description}</p> : null}
      </div>
      {actions ? <div className="flex gap-2">{actions}</div> : null}
    </div>
  );
}
