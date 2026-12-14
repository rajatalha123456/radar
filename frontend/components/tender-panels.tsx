"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CircleHelp, Download, FileArchive, ListChecks, Plus, Trash2, XCircle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AIBadge, ScoreBadge } from "@/components/tender-badges";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { AIProblemNote, Empty, ErrorText, Loading } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";
import {
  type Award,
  type ChecklistItem,
  describeEvent,
  fileUrl,
  formatMoney,
  humanize,
  type Tender,
  type TenderEvent,
} from "@/lib/tenders";
import { formatDate, formatDateTime } from "@/lib/utils";

type Props = { tender: Tender; onChange: (t: Tender) => void };

function aiFilled(t: Tender, field: string): boolean {
  return t.ai_fields.includes(field) && !t.corrected_fields.includes(field);
}

// ------------------------------------------------------------------ score (TR-05, TR-06)
export function ScorePanel({ tender, onChange, canWrite }: Props & { canWrite: boolean }) {
  const [editing, setEditing] = useState(false);
  const [score, setScore] = useState(String(tender.score ?? ""));
  const [reason, setReason] = useState("");
  const correct = useMutation({
    mutationFn: () =>
      api<Tender>(`/tenders/${tender.id}/score`, {
        method: "POST",
        body: { score: Number(score), reason: reason || undefined },
      }),
    onSuccess: (t) => {
      onChange(t);
      setEditing(false);
    },
  });
  const d = tender.score_details ?? {};
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            Relevance <ScoreBadge score={tender.score} />
            <AIBadge show={aiFilled(tender, "score")} />
          </CardTitle>
          {canWrite && !editing ? (
            <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
              Correct score
            </Button>
          ) : null}
        </div>
        {tender.filter_reason ? <CardDescription>IT check: {tender.filter_reason}</CardDescription> : null}
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {tender.score_reason ? <p dir="auto">{tender.score_reason}</p> : <p className="text-muted-foreground">Not scored yet.</p>}
        {d.matched_capabilities?.length ? (
          <div>
            <p className="mb-1 text-xs font-medium text-muted-foreground">Matched knowledge-base entries</p>
            <div className="flex flex-wrap gap-1">
              {/* One badge per knowledge-base item, named by its title; the AI cites chunks (kb:<item>:<n>). */}
              {[...new Set(d.matched_capabilities.map((c) => c.split(":")[1] ?? c))].map((id) => (
                <Link key={id} href={`/kb/${id}`}>
                  <Badge variant="outline" className="hover:bg-muted">
                    {tender.kb_titles?.[id] ?? "Deleted knowledge-base entry"}
                  </Badge>
                </Link>
              ))}
            </div>
          </div>
        ) : null}
        {d.risks?.length ? (
          <div>
            <p className="mb-1 text-xs font-medium text-muted-foreground">Risks</p>
            <ul className="list-disc pl-5">
              {d.risks.map((r) => (
                <li key={r} dir="auto">
                  {r}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {typeof d.confidence === "number" ? (
          <p className="text-xs text-muted-foreground">AI confidence {Math.round(d.confidence * 100)}%</p>
        ) : null}
        {editing ? (
          <form
            className="grid gap-3 rounded-md border border-border p-3"
            onSubmit={(e) => {
              e.preventDefault();
              correct.mutate();
            }}
          >
            <Field label="Score (0-100)">
              <Input type="number" min={0} max={100} required value={score} onChange={(e) => setScore(e.target.value)} />
            </Field>
            <Field label="Why" hint="Optional. Replaces the AI's reason.">
              <Textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} />
            </Field>
            <ErrorText error={correct.error} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={correct.isPending}>
                Save
              </Button>
            </div>
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ Go/No-Go (TR-08)
const CRITERION_ICON = {
  met: <CheckCircle2 className="size-4 text-success" />,
  not_met: <XCircle className="size-4 text-destructive" />,
  unclear: <CircleHelp className="size-4 text-warning" />,
};

export function GoNoGoPanel({
  tender,
  onChange,
  canAssess,
  canDecide,
}: Props & { canAssess: boolean; canDecide: boolean }) {
  const [decision, setDecision] = useState<"go" | "no_go">("go");
  const [reason, setReason] = useState("");
  const assess = useMutation({
    mutationFn: () => api<Tender>(`/tenders/${tender.id}/go-no-go/assess`, { method: "POST" }),
    onSuccess: onChange,
  });
  const decide = useMutation({
    mutationFn: () => api<Tender>(`/tenders/${tender.id}/go-no-go`, { method: "POST", body: { decision, reason } }),
    onSuccess: (t) => {
      onChange(t);
      setReason("");
    },
  });
  const g = tender.go_no_go ?? {};
  const status = tender.go_no_go_status;
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            Go/No-Go {status !== "idle" && status !== "done" ? <StatusBadge status={status} /> : null}
          </CardTitle>
          {canAssess ? (
            <Button size="sm" variant="outline" onClick={() => assess.mutate()} disabled={assess.isPending || status === "pending"}>
              {status === "done" ? "Check again" : "Run eligibility check"}
            </Button>
          ) : null}
        </div>
        <CardDescription>
          The AI compares the eligibility criteria with company documents and case studies. A Director makes the
          decision.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        <ErrorText error={assess.error} />
        {status !== "done" ? <AIProblemNote status={status} error={tender.ai_error} /> : null}
        {status === "done" && g.suggestion ? (
          <div className="grid gap-3">
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted-foreground">AI suggestion</span>
              <Badge variant={g.suggestion === "go" ? "success" : g.suggestion === "no_go" ? "destructive" : "warning"}>
                {humanize(g.suggestion)}
              </Badge>
              <AIBadge />
            </div>
            {g.reason ? <p dir="auto">{g.reason}</p> : null}
            {g.criteria?.length ? (
              <ul className="grid gap-2">
                {g.criteria.map((c, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="mt-0.5">{CRITERION_ICON[c.status]}</span>
                    <span>
                      <span dir="auto">{c.criterion}</span>
                      {c.evidence ? (
                        <span className="block text-xs text-muted-foreground" dir="auto">
                          {c.evidence}
                        </span>
                      ) : null}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
            {g.missing_documents?.length ? (
              <div>
                <p className="mb-1 text-xs font-medium text-destructive">Missing documents</p>
                <ul className="list-disc pl-5">
                  {g.missing_documents.map((m) => (
                    <li key={m}>{m}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {g.expiring_documents?.length ? (
              <div>
                <p className="mb-1 text-xs font-medium text-warning">Expire before the closing date</p>
                <ul className="list-disc pl-5">
                  {g.expiring_documents.map((m) => (
                    <li key={m}>{m}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        ) : status === "pending" ? (
          <Loading label="Checking eligibility…" />
        ) : null}
        {tender.decision ? (
          <div className="rounded-md border border-border p-3">
            <p className="flex items-center gap-2 font-medium">
              Decision:
              <Badge variant={tender.decision === "go" ? "success" : "destructive"}>
                {tender.decision === "go" ? "Go" : "No-Go"}
              </Badge>
            </p>
            {tender.decision_reason ? (
              <p className="mt-1" dir="auto">
                {tender.decision_reason}
              </p>
            ) : null}
            <p className="mt-1 text-xs text-muted-foreground">{formatDateTime(tender.decided_at)}</p>
          </div>
        ) : null}
        {canDecide ? (
          <form
            className="grid gap-3 border-t border-border pt-3"
            onSubmit={(e) => {
              e.preventDefault();
              decide.mutate();
            }}
          >
            <div className="flex gap-2">
              <Button type="button" size="sm" variant={decision === "go" ? "default" : "outline"} onClick={() => setDecision("go")}>
                Go
              </Button>
              <Button
                type="button"
                size="sm"
                variant={decision === "no_go" ? "destructive" : "outline"}
                onClick={() => setDecision("no_go")}
              >
                No-Go
              </Button>
            </div>
            <Field label="Reason">
              <Textarea required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} />
            </Field>
            <ErrorText error={decide.error} />
            <div className="flex justify-end">
              <Button type="submit" disabled={decide.isPending}>
                {tender.decision ? "Change decision" : "Record decision"}
              </Button>
            </div>
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ checklist and bid pack (TR-09)
export function ChecklistPanel({ tender, canWrite }: { tender: Tender; canWrite: boolean }) {
  const qc = useQueryClient();
  const key = ["tenders", tender.id, "checklist"];
  const [newItem, setNewItem] = useState("");
  const list = useQuery({ queryKey: key, queryFn: () => api<ChecklistItem[]>(`/tenders/${tender.id}/checklist`) });
  const set = (items: ChecklistItem[]) => qc.setQueryData(key, items);
  const generate = useMutation({
    mutationFn: () => api<ChecklistItem[]>(`/tenders/${tender.id}/checklist/generate`, { method: "POST" }),
    onSuccess: set,
  });
  const patch = useMutation({
    mutationFn: (body: { update?: Partial<ChecklistItem>[]; add?: Partial<ChecklistItem>[]; delete?: string[] }) =>
      api<ChecklistItem[]>(`/tenders/${tender.id}/checklist`, { method: "PATCH", body }),
    onSuccess: set,
  });
  const pack = useMutation({
    mutationFn: () =>
      api<{ docx_file_id: string; zip_file_id: string }>(`/tenders/${tender.id}/bid-pack`, { method: "POST" }),
  });
  const items = list.data ?? [];
  const ready = items.filter((i) => i.status !== "missing").length;
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>
            Compliance checklist{" "}
            {items.length ? (
              <span className="text-sm font-normal text-muted-foreground">
                {ready}/{items.length} ready
              </span>
            ) : null}
          </CardTitle>
          {canWrite ? (
            <div className="flex gap-2">
              <Button size="sm" variant="outline" onClick={() => generate.mutate()} disabled={generate.isPending}>
                <ListChecks /> {items.length ? "Rebuild" : "Build checklist"}
              </Button>
              <Button size="sm" onClick={() => pack.mutate()} disabled={pack.isPending}>
                <FileArchive /> {pack.isPending ? "Building…" : "Bid pack"}
              </Button>
            </div>
          ) : null}
        </div>
        <CardDescription>From the required documents, matched with company documents in the knowledge base.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <ErrorText error={list.error ?? generate.error ?? patch.error ?? pack.error} />
        {pack.data ? (
          <div className="flex flex-wrap gap-2 rounded-md border border-border p-3">
            <span className="text-xs text-muted-foreground">Bid pack ready:</span>
            <a className="inline-flex items-center gap-1 text-primary hover:underline" href={fileUrl(pack.data.docx_file_id)}>
              <Download className="size-3" /> Outline and checklist (DOCX)
            </a>
            <a className="inline-flex items-center gap-1 text-primary hover:underline" href={fileUrl(pack.data.zip_file_id)}>
              <Download className="size-3" /> All documents (ZIP)
            </a>
          </div>
        ) : null}
        {list.isLoading ? <Loading /> : null}
        {!list.isLoading && items.length === 0 ? <Empty>No checklist yet.</Empty> : null}
        <ul className="grid gap-2">
          {items.map((i) => (
            <li key={i.id} className="flex items-start gap-2">
              <Select
                className="h-8 w-36 shrink-0"
                value={i.status}
                disabled={!canWrite}
                aria-label={`Status of ${i.item}`}
                onChange={(e) =>
                  patch.mutate({ update: [{ id: i.id, status: e.target.value as ChecklistItem["status"] }] })
                }
              >
                <option value="missing">Missing</option>
                <option value="ready">Ready</option>
                <option value="not_applicable">Not applicable</option>
              </Select>
              <div className="min-w-0 flex-1">
                <span dir="auto" className={i.status === "not_applicable" ? "text-muted-foreground line-through" : ""}>
                  {i.item}
                </span>
                {!i.required ? <span className="ml-1 text-xs text-muted-foreground">(optional)</span> : null}
                {i.kb_item_id ? (
                  <Link href={`/kb/${i.kb_item_id}`} className="ml-2 text-xs text-primary hover:underline">
                    matched document
                  </Link>
                ) : null}
                {i.notes ? <p className="text-xs text-muted-foreground">{i.notes}</p> : null}
              </div>
              {canWrite ? (
                <button
                  className="rounded p-1 text-muted-foreground hover:bg-muted"
                  aria-label={`Delete ${i.item}`}
                  onClick={() => patch.mutate({ delete: [i.id] })}
                >
                  <Trash2 className="size-3.5" />
                </button>
              ) : null}
            </li>
          ))}
        </ul>
        {canWrite ? (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (newItem.trim().length >= 2) {
                patch.mutate({ add: [{ item: newItem.trim() }] });
                setNewItem("");
              }
            }}
          >
            <Input value={newItem} onChange={(e) => setNewItem(e.target.value)} placeholder="Add an item…" className="h-8" />
            <Button size="sm" variant="outline" type="submit">
              <Plus /> Add
            </Button>
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ award (TR-12)
export function AwardPanel({ tender, onChange, canWrite }: Props & { canWrite: boolean }) {
  const [editing, setEditing] = useState(false);
  const [v, setV] = useState({
    winner_name: tender.award?.winner_name ?? "",
    amount: tender.award?.amount ?? "",
    currency: tender.award?.currency ?? "PKR",
    awarded_at: tender.award?.awarded_at ?? "",
    notes: tender.award?.notes ?? "",
  });
  const save = useMutation({
    mutationFn: () =>
      api<Award>(`/tenders/${tender.id}/award`, {
        method: "POST",
        body: {
          winner_name: v.winner_name,
          amount: v.amount === "" ? undefined : v.amount,
          currency: v.currency,
          awarded_at: v.awarded_at || undefined,
          notes: v.notes || undefined,
        },
      }),
    onSuccess: (award) => {
      onChange({ ...tender, award });
      setEditing(false);
    },
  });
  const a = tender.award;
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <CardTitle>Award result</CardTitle>
          {canWrite && !editing ? (
            <Button size="sm" variant="outline" onClick={() => setEditing(true)}>
              {a ? "Edit" : "Record award"}
            </Button>
          ) : null}
        </div>
        <CardDescription>Who won and at what price, from the published result. Used for competitor analysis.</CardDescription>
      </CardHeader>
      <CardContent className="text-sm">
        {a && !editing ? (
          <dl className="grid grid-cols-[8rem_1fr] gap-y-1">
            <dt className="text-muted-foreground">Winner</dt>
            <dd dir="auto">{a.winner_name}</dd>
            <dt className="text-muted-foreground">Amount</dt>
            <dd>{formatMoney(a.amount, a.currency)}</dd>
            <dt className="text-muted-foreground">Awarded</dt>
            <dd>{formatDate(a.awarded_at)}</dd>
            {a.notes ? (
              <>
                <dt className="text-muted-foreground">Notes</dt>
                <dd dir="auto">{a.notes}</dd>
              </>
            ) : null}
          </dl>
        ) : null}
        {!a && !editing ? <p className="text-muted-foreground">Not recorded.</p> : null}
        {editing ? (
          <form
            className="grid gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <Field label="Winner">
              <Input required minLength={2} value={v.winner_name} onChange={(e) => setV({ ...v, winner_name: e.target.value })} />
            </Field>
            <div className="grid grid-cols-[1fr_6rem_1fr] gap-2">
              <Field label="Amount">
                <Input type="number" min={0} step="0.01" value={v.amount} onChange={(e) => setV({ ...v, amount: e.target.value })} />
              </Field>
              <Field label="Currency">
                <Select value={v.currency} onChange={(e) => setV({ ...v, currency: e.target.value })}>
                  <option>PKR</option>
                  <option>USD</option>
                </Select>
              </Field>
              <Field label="Award date">
                <Input type="date" value={v.awarded_at} onChange={(e) => setV({ ...v, awarded_at: e.target.value })} />
              </Field>
            </div>
            <Field label="Notes">
              <Textarea value={v.notes} onChange={(e) => setV({ ...v, notes: e.target.value })} rows={2} />
            </Field>
            <ErrorText error={save.error} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={save.isPending}>
                Save
              </Button>
            </div>
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ timeline (TR-10, TR-11)
export function TimelinePanel({ tenderId, version }: { tenderId: string; version: string }) {
  const events = useQuery({
    queryKey: ["tenders", tenderId, "events", version],
    queryFn: () => api<TenderEvent[]>(`/tenders/${tenderId}/events`),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Timeline</CardTitle>
      </CardHeader>
      <CardContent>
        {events.isLoading ? <Loading /> : null}
        <ErrorText error={events.error} />
        <ol className="grid gap-3 border-l border-border pl-4 text-sm">
          {events.data?.map((e) => (
            <li key={e.id} className="relative">
              <span className="absolute -left-[1.3rem] top-1.5 size-2 rounded-full bg-primary" />
              <p dir="auto">{describeEvent(e)}</p>
              <p className="text-xs text-muted-foreground">{formatDateTime(e.created_at)}</p>
            </li>
          ))}
        </ol>
        {events.data?.length === 0 ? <Empty>No events yet.</Empty> : null}
      </CardContent>
    </Card>
  );
}
