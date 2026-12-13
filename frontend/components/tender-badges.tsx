import { Sparkles } from "lucide-react";

import { Badge, StatusBadge } from "@/components/ui/badge";
import { daysLeftLabel, scoreVariant, stageLabel } from "@/lib/tenders";

export function ScoreBadge({ score }: { score: number | null | undefined }) {
  return (
    <Badge variant={scoreVariant(score)} title="Relevance score (0-100)">
      {score === null || score === undefined ? "—" : score}
    </Badge>
  );
}

export function DaysLeftBadge({ days }: { days: number | null | undefined }) {
  const { text, variant } = daysLeftLabel(days);
  return <Badge variant={variant}>{text}</Badge>;
}

export function StageBadge({ stage }: { stage: string }) {
  return <Badge variant="outline">{stageLabel(stage)}</Badge>;
}

// Marks a value the AI filled in that no person has checked yet (Section 10 UI rule).
export function AIBadge({ show = true }: { show?: boolean }) {
  if (!show) return null;
  return (
    <Badge variant="ai" title="Filled by AI. Check it against the tender document.">
      <Sparkles className="mr-1 size-3" /> AI
    </Badge>
  );
}

export function AIStatusBadge({ status }: { status: string }) {
  if (status === "done") return null;
  if (status === "ai_unavailable") return <Badge variant="destructive">AI unavailable</Badge>;
  if (status === "filtered_out") return <Badge variant="secondary">not IT</Badge>;
  return <StatusBadge status={status} />;
}
