"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Select, Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { FEEDBACK_STATUSES, type Feedback, type FeedbackPage, type FeedbackStatus } from "@/lib/pilot";
import { can } from "@/lib/permissions";
import { formatDateTime } from "@/lib/utils";

const STATUS_VARIANT = { new: "destructive", triaged: "warning", fixed: "success", wont_fix: "secondary" } as const;

function FeedbackCard({ item, canWrite }: { item: Feedback; canWrite: boolean }) {
  const qc = useQueryClient();
  const [note, setNote] = useState(item.admin_note ?? "");
  const update = useMutation({
    mutationFn: (body: { status?: FeedbackStatus; admin_note?: string }) =>
      api<Feedback>(`/feedback/${item.id}`, { method: "PATCH", body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["feedback"] }),
  });
  return (
    <Card data-testid="feedback-item">
      <CardContent className="grid gap-3 pt-5 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={STATUS_VARIANT[item.status]}>{FEEDBACK_STATUSES.find((s) => s.value === item.status)?.label}</Badge>
          <Badge variant="outline">{item.kind === "problem" ? "Problem" : "Suggestion"}</Badge>
          <span className="text-muted-foreground">
            {item.user_name ?? "Unknown user"} · {formatDateTime(item.created_at)}
          </span>
          <Link href={item.page_url} className="ml-auto text-primary hover:underline">
            {item.page_url}
          </Link>
        </div>
        <p className="whitespace-pre-wrap" dir="auto">
          {item.text}
        </p>
        {item.screenshot_file_id ? (
          <a href={`/api/v1/feedback/${item.id}/screenshot`} target="_blank" rel="noreferrer" className="text-primary hover:underline">
            Open screenshot
          </a>
        ) : null}
        {canWrite ? (
          <div className="grid gap-2 md:grid-cols-[12rem_1fr_auto] md:items-end">
            <Field label="Status">
              <Select value={item.status} onChange={(e) => update.mutate({ status: e.target.value as FeedbackStatus })}>
                {FEEDBACK_STATUSES.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Admin note">
              <Textarea className="min-h-9" rows={1} value={note} onChange={(e) => setNote(e.target.value)} />
            </Field>
            <Button variant="outline" onClick={() => update.mutate({ admin_note: note })} disabled={update.isPending || note === (item.admin_note ?? "")}>
              Save note
            </Button>
          </div>
        ) : item.admin_note ? (
          <p className="text-muted-foreground">Note: {item.admin_note}</p>
        ) : null}
        <ErrorText error={update.error} />
      </CardContent>
    </Card>
  );
}

// Pilot feedback (ENG-03): problems and suggestions from the "Report a problem" button.
export default function FeedbackAdminPage() {
  const { data: me } = useMe();
  const canWrite = can(me, "settings", "W");
  const [status, setStatus] = useState("");
  const list = useQuery({
    queryKey: ["feedback", status],
    queryFn: () => api<FeedbackPage>("/feedback", { query: { status, page_size: 50 } }),
    placeholderData: (prev) => prev,
  });
  return (
    <>
      <PageHeader
        title="Feedback"
        description="Problems and suggestions sent with the Report a problem button. Work through them in the weekly pilot review."
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter" className="w-48">
          <option value="">All ({Object.values(list.data?.counts ?? {}).reduce((a, b) => a + b, 0)})</option>
          {FEEDBACK_STATUSES.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label} ({list.data?.counts[s.value] ?? 0})
            </option>
          ))}
        </Select>
      </div>
      <ErrorText error={list.error} />
      {list.isLoading ? <Loading /> : null}
      <div className="grid gap-3">
        {list.data?.items.length ? (
          list.data.items.map((f) => <FeedbackCard key={f.id} item={f} canWrite={canWrite} />)
        ) : list.isLoading ? null : (
          <Empty>Nothing reported yet.</Empty>
        )}
      </div>
    </>
  );
}
