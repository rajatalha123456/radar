"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, ExternalLink, FileText, ListChecks, Pencil, RefreshCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { AccountTypePicker, SectorBadges, SectorPicker } from "@/components/sector-picker";
import { AIBadge, AIStatusBadge, ScoreBadge } from "@/components/tender-badges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { AIProblemNote, Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { type Account, personName } from "@/lib/accounts";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { usePeople } from "@/lib/people";
import { can } from "@/lib/permissions";
import { type Deadline, REG_STATUSES, type RegulatoryItem } from "@/lib/regulatory";
import { useAccountTypes } from "@/lib/sectors";
import { fileUrl, humanize } from "@/lib/tenders";
import { formatDate, formatDateTime } from "@/lib/utils";

function EditItem({ item, onDone }: { item: RegulatoryItem; onDone: () => void }) {
  const [v, setV] = useState({
    title: item.title,
    summary: item.summary ?? "",
    opportunity_score: item.opportunity_score === null ? "" : String(item.opportunity_score),
    affected_entity_types: item.affected_entity_types,
    sectors: item.sectors,
    deadlines: item.deadlines.map((d) => ({ ...d })) as Deadline[],
  });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const setDeadline = (i: number, patch: Partial<Deadline>) => set({ deadlines: v.deadlines.map((d, j) => (j === i ? { ...d, ...patch } : d)) });
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {};
      if (v.title !== item.title) body.title = v.title;
      if (v.summary !== (item.summary ?? "")) body.summary = v.summary || null;
      const score = v.opportunity_score === "" ? null : Number(v.opportunity_score);
      if (score !== item.opportunity_score && score !== null) body.opportunity_score = score;
      if ([...v.affected_entity_types].sort().join() !== [...item.affected_entity_types].sort().join()) body.affected_entity_types = v.affected_entity_types;
      if ([...v.sectors].sort().join() !== [...item.sectors].sort().join()) body.sectors = v.sectors;
      const deadlines = v.deadlines.filter((d) => d.date);
      if (JSON.stringify(deadlines) !== JSON.stringify(item.deadlines)) body.deadlines = deadlines;
      return api(`/regulatory/${item.id}`, { method: "PATCH", body });
    },
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <Field label="Title">
        <Input required minLength={3} value={v.title} onChange={(e) => set({ title: e.target.value })} dir="auto" />
      </Field>
      <Field label="Summary">
        <Textarea rows={5} value={v.summary} onChange={(e) => set({ summary: e.target.value })} dir="auto" />
      </Field>
      <Field label="Opportunity score (0–100)">
        <Input type="number" min={0} max={100} value={v.opportunity_score} onChange={(e) => set({ opportunity_score: e.target.value })} />
      </Field>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Affected account types</span>
        <AccountTypePicker value={v.affected_entity_types} onChange={(affected_entity_types) => set({ affected_entity_types })} label="Affected account types" />
      </div>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Sectors</span>
        <SectorPicker value={v.sectors} onChange={(sectors) => set({ sectors })} />
      </div>
      <div className="grid gap-2">
        <span className="text-sm font-medium">Compliance deadlines</span>
        {v.deadlines.map((d, i) => (
          <div key={i} className="flex gap-2">
            <Input type="date" required value={d.date} onChange={(e) => setDeadline(i, { date: e.target.value })} aria-label={`Deadline ${i + 1} date`} className="w-44" />
            <Input value={d.description} onChange={(e) => setDeadline(i, { description: e.target.value })} aria-label={`Deadline ${i + 1} description`} placeholder="What is due" />
            <Button type="button" variant="ghost" size="icon" aria-label={`Remove deadline ${i + 1}`} onClick={() => set({ deadlines: v.deadlines.filter((_, j) => j !== i) })}>
              <Trash2 />
            </Button>
          </div>
        ))}
        <div>
          <Button type="button" variant="outline" size="sm" onClick={() => set({ deadlines: [...v.deadlines, { date: "", description: "" }] })}>
            Add deadline
          </Button>
        </div>
      </div>
      <ErrorText error={save.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          Save
        </Button>
      </div>
    </form>
  );
}

function Draft({ item, field, label, canWrite, onSaved }: { item: RegulatoryItem; field: "advisory_draft" | "linkedin_draft"; label: string; canWrite: boolean; onSaved: () => void }) {
  const [text, setText] = useState(item[field] ?? "");
  const [copied, setCopied] = useState(false);
  const save = useMutation({
    mutationFn: () => api(`/regulatory/${item.id}`, { method: "PATCH", body: { [field]: text } }),
    onSuccess: onSaved,
  });
  return (
    <div className="grid gap-2">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">
          {label} <AIBadge show={item.ai_fields.includes(field) && !item.corrected_fields.includes(field)} />
        </span>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={async () => {
            await navigator.clipboard.writeText(text);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
        >
          <Copy /> {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <Textarea rows={7} value={text} onChange={(e) => setText(e.target.value)} readOnly={!canWrite} aria-label={label} dir="auto" />
      <ErrorText error={save.error} />
      {canWrite && text !== (item[field] ?? "") ? (
        <div className="flex justify-end">
          <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>
            Save draft
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function AddAccount({ itemId, onDone }: { itemId: string; onDone: () => void }) {
  const [q, setQ] = useState("");
  const accounts = useQuery({
    queryKey: ["accounts", "search", q],
    queryFn: () => api<Page<Account>>("/accounts", { query: { q, page_size: 20, sort: "name" } }),
    enabled: q.length >= 2,
  });
  const add = useMutation({
    mutationFn: (account_id: string) => api(`/regulatory/${itemId}/accounts`, { method: "POST", body: { account_id } }),
    onSuccess: onDone,
  });
  return (
    <div className="grid gap-3">
      <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type at least 2 letters of the account name" aria-label="Find account" autoFocus dir="auto" />
      <ErrorText error={add.error} />
      <ul className="grid gap-1">
        {accounts.data?.items.map((a) => (
          <li key={a.id}>
            <button type="button" className="w-full rounded-md px-2 py-1 text-start text-sm hover:bg-muted" onClick={() => add.mutate(a.id)} dir="auto">
              {a.name}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

// Regulatory item (RW-03..RW-07): the AI summary, affected accounts, tasks, drafts and deadlines.
export default function RegulatoryItemPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const people = usePeople();
  const types = useAccountTypes();
  const canWrite = can(me, "regulatory", "W");
  const [dialog, setDialog] = useState<"edit" | "account" | null>(null);
  const [showText, setShowText] = useState(false);
  const key = ["regulatory", id];
  const item = useQuery({
    queryKey: key,
    queryFn: () => api<RegulatoryItem>(`/regulatory/${id}`),
    refetchInterval: (q) => (["pending", "waiting_quota"].includes(q.state.data?.ai_status ?? "") ? 4000 : false),
  });
  const refresh = () => {
    setDialog(null);
    qc.invalidateQueries({ queryKey: ["regulatory"] });
  };
  const action = useMutation({
    mutationFn: (path: string) => api(`/regulatory/${id}/${path}`, { method: "POST" }),
    onSuccess: () => {
      refresh();
      qc.invalidateQueries({ queryKey: ["tasks"] });
    },
  });
  const status = useMutation({
    mutationFn: (value: string) => api(`/regulatory/${id}`, { method: "PATCH", body: { status: value } }),
    onSuccess: refresh,
  });

  if (item.isLoading) return <Loading />;
  if (!item.data) return <ErrorText error={item.error ?? "Not found"} />;
  const r = item.data;
  const ai = (field: string) => r.ai_fields.includes(field) && !r.corrected_fields.includes(field);
  const typeName = (slug: string) => types.data?.find((t) => t.slug === slug)?.name ?? humanize(slug);
  const details = r.ai_details ?? {};
  const pendingTasks = r.impacts.filter((i) => !i.task_id).length;

  return (
    <>
      <PageHeader
        title={r.title}
        description={`${r.regulator}${r.ref_no ? ` · ${r.ref_no}` : ""} · published ${formatDate(r.published_at ?? r.created_at)}`}
        actions={
          <div className="flex flex-wrap gap-2">
            {r.url ? (
              <Button variant="outline" asChild>
                <a href={r.url} target="_blank" rel="noopener noreferrer">
                  <ExternalLink /> Original
                </a>
              </Button>
            ) : null}
            {r.file_id ? (
              <Button variant="outline" asChild>
                <a href={fileUrl(r.file_id)} target="_blank" rel="noopener noreferrer">
                  <FileText /> Document
                </a>
              </Button>
            ) : null}
            {canWrite ? (
              <>
                <Button variant="outline" onClick={() => setDialog("edit")}>
                  <Pencil /> Edit
                </Button>
                <Button variant="outline" onClick={() => action.mutate("reprocess")} disabled={action.isPending}>
                  <RefreshCw /> Run AI again
                </Button>
              </>
            ) : null}
          </div>
        }
      />
      <ErrorText error={action.error ?? status.error} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="grid gap-4 lg:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                Summary <AIBadge show={ai("summary")} /> <AIStatusBadge status={r.ai_status} />
              </CardTitle>
              <AIProblemNote status={r.ai_status} error={r.ai_error} className="text-sm text-destructive" />
            </CardHeader>
            <CardContent className="grid gap-3 text-sm">
              {r.summary ? (
                <p className="whitespace-pre-line" dir="auto">
                  {r.summary}
                </p>
              ) : (
                <Empty>No summary yet.</Empty>
              )}
              {details.what_changed?.length ? (
                <div>
                  <p className="font-medium">What changed</p>
                  <ul className="list-disc pl-5">
                    {details.what_changed.map((w, i) => (
                      <li key={i} dir="auto">
                        {w}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {details.reason ? (
                <p>
                  <span className="font-medium">Why it matters to Novu: </span>
                  {details.reason}
                </p>
              ) : null}
              {details.matching_offers?.length ? (
                <div>
                  <p className="font-medium">Matching offers</p>
                  <ul className="grid gap-1">
                    {details.matching_offers.map((o) => (
                      <li key={o.kb_id}>
                        <Link href={`/kb/${o.kb_id}`} className="text-primary hover:underline">
                          {o.offer}
                        </Link>{" "}
                        <span className="text-muted-foreground">— {o.why}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {details.dropped_account_types?.length ? (
                <p className="text-xs text-muted-foreground">
                  The AI also named {details.dropped_account_types.join(", ")}, which are not account types here, so they were ignored.
                </p>
              ) : null}
              {details.account_types_from_source ? (
                <p className="text-xs text-muted-foreground">Affected account types come from the source settings because the AI gave none we know.</p>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between gap-2">
              <div>
                <CardTitle>Affected accounts ({r.impacts.length})</CardTitle>
                <CardDescription>Accounts of the affected types, plus any added by hand. Each gets a follow-up task for its owner.</CardDescription>
              </div>
              {canWrite ? (
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="outline" onClick={() => setDialog("account")}>
                    Add account
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => action.mutate("link-accounts")} disabled={action.isPending}>
                    Link again
                  </Button>
                  <Button size="sm" onClick={() => action.mutate("create-tasks")} disabled={action.isPending || pendingTasks === 0}>
                    <ListChecks /> Create tasks{pendingTasks ? ` (${pendingTasks})` : ""}
                  </Button>
                </div>
              ) : null}
            </CardHeader>
            <CardContent>
              {r.impacts.length ? (
                <Table>
                  <THead>
                    <TR className="hover:bg-transparent">
                      <TH>Account</TH>
                      <TH>Owner</TH>
                      <TH>Matched by</TH>
                      <TH>Task</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {r.impacts.map((i) => (
                      <TR key={i.account_id} data-testid="impact-row">
                        <TD>
                          <Link href={`/accounts/${i.account_id}`} className="hover:underline" dir="auto">
                            {i.account_name}
                          </Link>
                        </TD>
                        <TD>{personName(i.owner_id, people.data)}</TD>
                        <TD>{humanize(i.matched_by)}</TD>
                        <TD>{i.task_id ? humanize(i.task_status ?? "open") : "—"}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              ) : (
                <Empty>No accounts linked yet.</Empty>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Drafts</CardTitle>
              <CardDescription>Written by the AI for a person to check and send. Nothing is sent automatically.</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <Draft key={`a-${r.advisory_draft}`} item={r} field="advisory_draft" label="Client advisory" canWrite={canWrite} onSaved={refresh} />
              <Draft key={`l-${r.linkedin_draft}`} item={r} field="linkedin_draft" label="LinkedIn post" canWrite={canWrite} onSaved={refresh} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle>Text of the notice</CardTitle>
              <Button size="sm" variant="ghost" onClick={() => setShowText(!showText)} aria-expanded={showText}>
                {showText ? "Hide" : "Show"}
              </Button>
            </CardHeader>
            {showText ? (
              <CardContent>
                <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap text-xs" dir="auto">
                  {r.raw_text || "No text was extracted."}
                </pre>
              </CardContent>
            ) : null}
          </Card>
        </div>

        <div className="grid content-start gap-4">
          <Card>
            <CardHeader>
              <CardTitle>Details</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-3 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">Opportunity score</span>
                <span className="flex items-center gap-1">
                  <ScoreBadge score={r.opportunity_score} /> <AIBadge show={ai("opportunity_score")} />
                </span>
              </div>
              <Field label="Status">
                <Select value={r.status} disabled={!canWrite || status.isPending} onChange={(e) => status.mutate(e.target.value)}>
                  {REG_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {humanize(s)}
                    </option>
                  ))}
                </Select>
              </Field>
              <div>
                <p className="text-muted-foreground">
                  Affected account types <AIBadge show={ai("affected_entity_types")} />
                </p>
                <div className="mt-1 flex flex-wrap gap-1">
                  {r.affected_entity_types.length ? (
                    r.affected_entity_types.map((t) => (
                      <Badge key={t} variant="outline">
                        {typeName(t)}
                      </Badge>
                    ))
                  ) : (
                    <span>—</span>
                  )}
                </div>
              </div>
              <div>
                <p className="text-muted-foreground">Sectors</p>
                <div className="mt-1">
                  <SectorBadges tags={r.sector_tags} />
                </div>
              </div>
              <div className="text-xs text-muted-foreground">
                <p>Added {formatDateTime(r.created_at)} ({humanize(r.origin)})</p>
                {r.linked_at ? <p>Accounts linked {formatDateTime(r.linked_at)}</p> : null}
                {r.tasks_created_at ? <p>Tasks created {formatDateTime(r.tasks_created_at)}</p> : null}
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                Deadlines <AIBadge show={ai("deadlines")} />
              </CardTitle>
            </CardHeader>
            <CardContent>
              {r.deadlines.length ? (
                <ul className="grid gap-2 text-sm">
                  {[...r.deadlines]
                    .sort((a, b) => a.date.localeCompare(b.date))
                    .map((d, i) => (
                      <li key={i}>
                        <span className="font-medium">{formatDate(d.date)}</span> — <span dir="auto">{d.description}</span>
                      </li>
                    ))}
                </ul>
              ) : (
                <Empty>No deadlines found.</Empty>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
      <Dialog open={dialog === "edit"} onClose={() => setDialog(null)} title="Edit notice" className="max-w-2xl">
        {dialog === "edit" ? <EditItem item={r} onDone={refresh} /> : null}
      </Dialog>
      <Dialog open={dialog === "account"} onClose={() => setDialog(null)} title="Link an account">
        {dialog === "account" ? <AddAccount itemId={r.id} onDone={refresh} /> : null}
      </Dialog>
    </>
  );
}
