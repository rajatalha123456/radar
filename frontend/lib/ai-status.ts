import { formatDateTime } from "@/lib/utils";

/** A plain-language explanation of an AI step that did not finish, for any screen. */
export type AIProblem = { title: string; detail: string; tone: "warning" | "destructive" };

const RETRY_AT = /until (\d{4}-\d{2}-\d{2}T[\d:.]+(?:[+-]\d{2}:\d{2}|Z)?)/;

/**
 * Turns an AI status and the raw error text into a message people can act on.
 * Returns null when there is nothing to report (done, queued, running, not started).
 * The raw error stays available to Admins in the job monitor and AI usage screens.
 */
export function aiProblem(status: string | null | undefined, error?: string | null): AIProblem | null {
  const raw = (error ?? "").trim();
  switch (status) {
    case "waiting_quota": {
      const until = raw.match(RETRY_AT)?.[1];
      return {
        title: "The AI is busy or today's free AI quota is used up",
        detail:
          (until
            ? `This step runs again automatically after ${formatDateTime(until)}.`
            : "This step runs again automatically when the AI is available.") +
          " Nothing is lost; you can also fill the fields yourself.",
        tone: "warning",
      };
    }
    case "ai_unavailable":
      if (/confidential/i.test(raw)) {
        return { title: "AI is off for this record", detail: raw, tone: "warning" };
      }
      return {
        title: "AI is not available",
        detail: "No AI provider is configured or allowed for this step. Ask the Admin to check Settings → AI.",
        tone: "destructive",
      };
    case "needs_review":
    case "failed":
      return {
        title: "The AI answer could not be used",
        detail: "Check or fill these fields yourself, or try again later.",
        tone: "destructive",
      };
    default:
      return null;
  }
}
