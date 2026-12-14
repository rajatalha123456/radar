"use client";

import { useQuery } from "@tanstack/react-query";
import { Copy } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { AIProblemNote, ErrorText } from "@/components/ui/feedback";
import { Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";
import { aiStepLabel, type Brief } from "@/lib/assist";

// Shared Architect Assist pieces: the research brief (AA-02) and the reply draft (AA-03).
export function BriefView({ brief, status, error }: { brief: Brief | null; status: string; error: string | null }) {
  const step = aiStepLabel(status);
  return (
    <div className="grid gap-3 text-sm" data-testid="research-brief">
      <div className="flex items-center gap-2">
        <span className="font-medium">Research brief</span>
        <Badge variant={step.variant}>{step.label}</Badge>
      </div>
      <AIProblemNote status={status} error={error} className="text-xs text-muted-foreground" />
      {brief ? (
        <>
          <p dir="auto">{brief.company_summary}</p>
          {brief.likely_needs?.length ? (
            <div>
              <p className="text-xs font-medium text-muted-foreground">Likely needs</p>
              <ul className="list-disc pl-5">
                {brief.likely_needs.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {brief.matching_offers?.length ? (
            <div>
              <p className="text-xs font-medium text-muted-foreground">Matching case studies and products</p>
              <ul className="list-disc pl-5">
                {brief.matching_offers.map((o) => (
                  <li key={o.kb_id}>
                    {o.offer}
                    {o.why ? <span className="text-muted-foreground"> — {o.why}</span> : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {brief.history_summary ? (
            <p>
              <span className="text-xs font-medium text-muted-foreground">Past interactions: </span>
              {brief.history_summary}
            </p>
          ) : null}
          {brief.questions_to_ask?.length ? (
            <div>
              <p className="text-xs font-medium text-muted-foreground">Questions to ask on the call</p>
              <ul className="list-disc pl-5">
                {brief.questions_to_ask.map((q) => (
                  <li key={q}>{q}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <p className="text-xs text-muted-foreground">
            {brief.sector ? `Sector: ${brief.sector} · ` : ""}
            {brief.website_read ? `Website read: ${brief.website}` : brief.website_error ? `Website not read: ${brief.website_error}` : "No website"}
            {typeof brief.confidence === "number" ? ` · Confidence ${Math.round(brief.confidence * 100)}%` : ""}
          </p>
          <p className="text-xs text-muted-foreground">AI-generated: check before relying on it.</p>
        </>
      ) : null}
    </div>
  );
}

export function ReplyDraft({ inquiryId }: { inquiryId: string }) {
  const [copied, setCopied] = useState(false);
  const draft = useQuery({
    queryKey: ["inquiry-reply", inquiryId],
    queryFn: () => api<{ text: string }>(`/inquiries/${inquiryId}/reply-draft`),
  });
  if (!draft.data) return <ErrorText error={draft.error} />;
  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">Reply draft</span>
        <Button
          size="sm"
          variant="outline"
          onClick={async () => {
            await navigator.clipboard?.writeText(draft.data.text);
            setCopied(true);
          }}
        >
          <Copy /> {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <Textarea readOnly rows={8} value={draft.data.text} aria-label="Reply draft" />
      <p className="text-xs text-muted-foreground">The system never sends this. Copy it into your own e-mail or WhatsApp and edit it first.</p>
    </div>
  );
}
