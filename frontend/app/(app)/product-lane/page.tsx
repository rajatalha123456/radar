"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, Check, Copy, ExternalLink, Pause, Plus, Search, Send, ShieldAlert, Upload, UserPlus } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { ExportButton } from "@/components/export-button";
import { ImportForm } from "@/components/import-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { AIProblemNote, Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import {
  categoryInfo,
  DEMO_LABELS,
  type Enrollment,
  type Lead,
  type Message,
  messageStatusLabel,
  nextDemoOptions,
  type OutreachStatus,
  type Product,
  REPLY_CATEGORIES,
  renderTemplate,
  type Sequence,
  sequenceBadge,
  type Step,
  type Suppression,
  TEMPLATE_VARS,
  templateErrors,
  windowSummary,
} from "@/lib/outreach";
import { can } from "@/lib/permissions";
import { formatDateTime, splitList } from "@/lib/utils";

const TABS = [
  { value: "leads", label: "Leads" },
  { value: "sequences", label: "Sequences" },
  { value: "replies", label: "Replies" },
  { value: "outbox", label: "Outbox" },
  { value: "suppression", label: "Suppression list" },
  { value: "products", label: "Products & ICP" },
] as const;

function useProducts() {
  return useQuery({ queryKey: ["products"], queryFn: () => api<Product[]>("/products") });
}

function useStatus() {
  return useQuery({ queryKey: ["outreach-status"], queryFn: () => api<OutreachStatus>("/outreach/status") });
}

function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button
      size="sm"
      variant="outline"
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        });
      }}
    >
      {done ? <Check /> : <Copy />} {done ? "Copied" : label}
    </Button>
  );
}

// ------------------------------------------------------------------ status banner
function SendingBanner() {
  const status = useStatus();
  if (!status.data) return null;
  const s = status.data;
  return (
    <Card className="mb-4" data-testid="sending-banner">
      <CardContent className="flex flex-wrap items-center gap-3 pt-5 text-sm">
        {s.sending_enabled ? (
          <Badge variant="warning">Sending is ON: approved steps go out by e-mail</Badge>
        ) : (
          <Badge variant="secondary">
            <ShieldAlert className="mr-1 size-3" /> Simulated mode: nothing is e-mailed
          </Badge>
        )}
        <span className="text-muted-foreground">Window {windowSummary(s.window)}</span>
        <span className="text-muted-foreground">{s.window.open_now ? "Open now" : `Next opening ${formatDateTime(s.window.next_open)}`}</span>
        {s.mailboxes.length ? (
          s.mailboxes.map((b) => (
            <span key={b.id} className="text-muted-foreground">
              {b.email}: {b.sent_today}/{b.daily_limit} today
            </span>
          ))
        ) : (
          <span className="text-warning">No mailbox is switched on for outreach (Admin → Mailboxes).</span>
        )}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ leads (PL-02, PL-03, PL-07)
function LeadDetail({ lead, canWrite }: { lead: Lead; canWrite: boolean }) {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["leads"] });
  const enrich = useMutation({ mutationFn: () => api<Lead>(`/product-leads/${lead.id}/enrich`, { method: "POST" }), onSuccess: refresh });
  const demo = useMutation({
    mutationFn: (status: string) => api<Lead>(`/product-leads/${lead.id}/demo`, { body: { status } }),
    onSuccess: refresh,
  });
  const addContact = useMutation({
    mutationFn: (email: string) => api(`/product-leads/${lead.id}/contacts`, { body: { email } }),
    onSuccess: refresh,
  });
  const found = lead.enrichment;
  return (
    <div className="grid gap-4 text-sm md:grid-cols-2">
      <div className="grid content-start gap-2">
        <p className="text-muted-foreground">
          Source: {lead.source} · Website: {lead.website ?? "none"}
        </p>
        {lead.notes ? <p dir="auto">{lead.notes}</p> : null}
        {canWrite ? (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={() => enrich.mutate()} disabled={enrich.isPending || !lead.website}>
              <Search /> {lead.enriched_at ? "Read website again" : "Read website"}
            </Button>
            <Button asChild size="sm" variant="ghost">
              <Link href={`/accounts/${lead.account_id}`}>
                <ExternalLink /> Account
              </Link>
            </Button>
          </div>
        ) : null}
        <ErrorText error={enrich.error ?? demo.error ?? addContact.error} />
        {found ? (
          <div className="grid gap-2 rounded-md border p-3" data-testid="enrichment">
            <p className="text-xs text-muted-foreground">From {found.pages?.join(", ")}</p>
            {found.description ? <p dir="auto">{found.description}</p> : null}
            {found.phones?.length ? <p>Phones: {found.phones.join(", ")}</p> : null}
            {found.emails?.map((e) => (
              <div key={e} className="flex items-center justify-between gap-2">
                <span>{e}</span>
                {canWrite ? (
                  <Button size="sm" variant="outline" onClick={() => addContact.mutate(e)} disabled={addContact.isPending}>
                    <UserPlus /> Add as contact
                  </Button>
                ) : null}
              </div>
            ))}
          </div>
        ) : null}
      </div>
      <div className="grid content-start gap-2">
        <p className="font-medium">Demo: {DEMO_LABELS[lead.demo_status] ?? lead.demo_status}</p>
        {canWrite && nextDemoOptions(lead.demo_status).length ? (
          <Field label="Move demo to">
            <Select value="" onChange={(e) => e.target.value && demo.mutate(e.target.value)} aria-label="Demo status">
              <option value="">Choose…</option>
              {nextDemoOptions(lead.demo_status).map((s) => (
                <option key={s} value={s}>
                  {DEMO_LABELS[s]}
                </option>
              ))}
            </Select>
          </Field>
        ) : null}
        <ul className="text-xs text-muted-foreground">
          {lead.demo_history.map((h, i) => (
            <li key={i}>
              {formatDateTime(h.at)} · {DEMO_LABELS[h.status]} · {h.by_name}
              {h.note ? ` · ${h.note}` : ""}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function EnrollDialog({ leadIds, onDone }: { leadIds: string[]; onDone: () => void }) {
  const status = useStatus();
  const seqs = useQuery({ queryKey: ["sequences"], queryFn: () => api<Sequence[]>("/sequences") });
  const [seqId, setSeqId] = useState("");
  const [boxId, setBoxId] = useState("");
  const enroll = useMutation({
    mutationFn: () =>
      api<{ enrolled: number; skipped: { name: string; reason: string }[] }>(`/sequences/${seqId}/enroll`, {
        body: { mailbox_id: boxId || status.data?.mailboxes[0]?.id, lead_ids: leadIds },
      }),
  });
  return (
    <div className="grid gap-3">
      <Field label="Sequence" hint="A draft sequence can take enrolments; nothing is sent until it is approved.">
        <Select value={seqId} onChange={(e) => setSeqId(e.target.value)} aria-label="Sequence">
          <option value="">Choose…</option>
          {seqs.data?.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name} ({sequenceBadge(s.status).label})
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Send from">
        <Select value={boxId} onChange={(e) => setBoxId(e.target.value)} aria-label="Mailbox">
          {status.data?.mailboxes.map((b) => (
            <option key={b.id} value={b.id}>
              {b.email}
            </option>
          ))}
        </Select>
      </Field>
      <ErrorText error={enroll.error} />
      {enroll.data ? (
        <div className="text-sm" data-testid="enroll-result">
          <p>{enroll.data.enrolled} enrolled.</p>
          {enroll.data.skipped.map((s) => (
            <p key={s.name} className="text-muted-foreground">
              Skipped {s.name}: {s.reason}
            </p>
          ))}
          <Button className="mt-2" onClick={onDone}>
            Done
          </Button>
        </div>
      ) : (
        <Button onClick={() => enroll.mutate()} disabled={!seqId || enroll.isPending}>
          Enrol {leadIds.length} lead{leadIds.length === 1 ? "" : "s"}
        </Button>
      )}
    </div>
  );
}

function LeadsTab({ canWrite }: { canWrite: boolean }) {
  const qc = useQueryClient();
  const products = useProducts();
  const [filters, setFilters] = useState({ product_kb_id: "", q: "", demo_status: "" });
  const [open, setOpen] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [importing, setImporting] = useState(false);
  const [enrolling, setEnrolling] = useState(false);
  const leads = useQuery({
    queryKey: ["leads", filters],
    queryFn: () => api<Page<Lead>>("/product-leads", { query: { ...filters, page_size: 100 } }),
    placeholderData: (prev) => prev,
  });
  const toggle = (id: string) => setSelected(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
  return (
    <>
      <Card className="mb-4">
        <CardContent className="grid gap-3 pt-5 md:grid-cols-4">
          <Select value={filters.product_kb_id} onChange={(e) => setFilters({ ...filters, product_kb_id: e.target.value })} aria-label="Product">
            <option value="">All products</option>
            {products.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </Select>
          <Input value={filters.q} onChange={(e) => setFilters({ ...filters, q: e.target.value })} placeholder="Search company…" aria-label="Search leads" dir="auto" />
          <Select value={filters.demo_status} onChange={(e) => setFilters({ ...filters, demo_status: e.target.value })} aria-label="Demo filter">
            <option value="">Any demo status</option>
            {Object.entries(DEMO_LABELS).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </Select>
          {canWrite ? (
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => setImporting(true)} disabled={!filters.product_kb_id}>
                <Upload /> Import CSV
              </Button>
              <Button onClick={() => setEnrolling(true)} disabled={!selected.length}>
                <Send /> Enrol ({selected.length})
              </Button>
            </div>
          ) : null}
        </CardContent>
      </Card>
      <ErrorText error={leads.error} />
      {leads.isLoading ? <Loading /> : null}
      <Card>
        <CardHeader>
          <CardTitle>{leads.data?.total ?? 0} leads</CardTitle>
          <CardDescription>Best fit first. Choose a product to import a CSV list onto it.</CardDescription>
        </CardHeader>
        <CardContent>
          {leads.data?.items.length ? (
            <Table>
              <THead>
                <TR className="hover:bg-transparent">
                  <TH className="w-8" />
                  <TH>Company</TH>
                  <TH>Product</TH>
                  <TH>Contact</TH>
                  <TH>Fit</TH>
                  <TH>Status</TH>
                  <TH>Sequence</TH>
                  <TH>Demo</TH>
                </TR>
              </THead>
              <TBody>
                {leads.data.items.map((l) => [
                  <TR key={l.id} data-testid="lead-row">
                    <TD>
                      <input type="checkbox" aria-label={`Select ${l.account_name}`} checked={selected.includes(l.id)} onChange={() => toggle(l.id)} />
                    </TD>
                    <TD dir="auto" className="cursor-pointer font-medium" onClick={() => setOpen(open === l.id ? null : l.id)}>
                      {l.account_name}
                    </TD>
                    <TD>{l.product_title}</TD>
                    <TD dir="auto">{l.contact_email ?? <span className="text-muted-foreground">no e-mail</span>}</TD>
                    <TD>{l.fit_score ?? "–"}</TD>
                    <TD>{l.status}</TD>
                    <TD>{l.enrollment_status ?? "–"}</TD>
                    <TD>{DEMO_LABELS[l.demo_status] ?? l.demo_status}</TD>
                  </TR>,
                  open === l.id ? (
                    <TR key={`${l.id}-d`} className="hover:bg-transparent">
                      <TD colSpan={8}>
                        <LeadDetail lead={l} canWrite={canWrite} />
                      </TD>
                    </TR>
                  ) : null,
                ])}
              </TBody>
            </Table>
          ) : (
            <Empty>No leads yet. Import a CSV, add a directory source with a product, or send signals here from the Signals inbox.</Empty>
          )}
        </CardContent>
      </Card>
      <Dialog open={importing} onClose={() => setImporting(false)} title="Import leads from CSV">
        <ImportForm
          path={`/product-leads/import?product_kb_id=${filters.product_kb_id}`}
          columns="company, website, city, contact, email, title, phone, notes"
          onDone={() => qc.invalidateQueries({ queryKey: ["leads"] })}
        />
      </Dialog>
      <Dialog open={enrolling} onClose={() => setEnrolling(false)} title="Enrol leads in a sequence">
        <EnrollDialog
          leadIds={selected}
          onDone={() => {
            setEnrolling(false);
            setSelected([]);
            qc.invalidateQueries({ queryKey: ["leads"] });
            qc.invalidateQueries({ queryKey: ["sequences"] });
          }}
        />
      </Dialog>
    </>
  );
}

// ------------------------------------------------------------------ sequences (PL-04)
const SAMPLE = { first_name: "Ayesha", name: "Ayesha Khan", company: "Example Textiles", sender_name: "Your name", first_line: "[AI first line for this person]" };

function SequenceEditor({ sequence, onDone }: { sequence?: Sequence; onDone: () => void }) {
  const products = useProducts();
  const [form, setForm] = useState({
    name: sequence?.name ?? "",
    product_kb_id: sequence?.product_kb_id ?? "",
    personalize: sequence?.personalize ?? true,
    steps: (sequence?.steps.length
      ? sequence.steps
      : [{ delay_days: 0, subject_template: "{{product}} for {{company}}", body_template: "Dear {{first_name}},\n\n{{first_line}}\n\n\n\nRegards,\n{{sender_name}}" }]) as Step[],
  });
  const save = useMutation({
    mutationFn: () => {
      const body = { ...form, product_kb_id: form.product_kb_id || null };
      return sequence ? api<Sequence>(`/sequences/${sequence.id}`, { method: "PATCH", body }) : api<Sequence>("/sequences", { body });
    },
    onSuccess: onDone,
  });
  const product = products.data?.find((p) => p.id === form.product_kb_id)?.title ?? "";
  const setStep = (i: number, patch: Partial<Step>) => setForm({ ...form, steps: form.steps.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const errors = form.steps.flatMap((s) => templateErrors(`${s.subject_template}\n${s.body_template}`));
  return (
    <form
      className="grid gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      {sequence?.status === "approved" ? (
        <p className="rounded-md bg-warning/15 p-2 text-sm text-warning">Saving changes sends this sequence back to draft. It must be approved again before anything is sent.</p>
      ) : null}
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Name">
          <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
        </Field>
        <Field label="Product">
          <Select value={form.product_kb_id} onChange={(e) => setForm({ ...form, product_kb_id: e.target.value })}>
            <option value="">None</option>
            {products.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={form.personalize} onChange={(e) => setForm({ ...form, personalize: e.target.checked })} /> AI writes {"{{first_line}}"} for each lead
        (not for confidential accounts)
      </label>
      <p className="text-xs text-muted-foreground">Variables: {TEMPLATE_VARS.map((v) => `{{${v}}}`).join(" ")}. An unsubscribe footer is added to every e-mail.</p>
      {form.steps.map((s, i) => (
        <Card key={i}>
          <CardContent className="grid gap-2 pt-4 md:grid-cols-2">
            <div className="grid gap-2">
              <div className="flex items-center gap-2">
                <span className="text-sm font-medium">Step {i + 1}</span>
                {i > 0 ? (
                  <>
                    <Input
                      type="number"
                      min={1}
                      max={60}
                      className="w-20"
                      value={s.delay_days}
                      onChange={(e) => setStep(i, { delay_days: Number(e.target.value) })}
                      aria-label={`Step ${i + 1} wait days`}
                    />
                    <span className="text-xs text-muted-foreground">days after the previous step</span>
                    <Button type="button" size="sm" variant="ghost" onClick={() => setForm({ ...form, steps: form.steps.filter((_, j) => j !== i) })}>
                      Remove
                    </Button>
                  </>
                ) : null}
              </div>
              <Input value={s.subject_template} onChange={(e) => setStep(i, { subject_template: e.target.value })} aria-label={`Step ${i + 1} subject`} />
              <Textarea rows={7} value={s.body_template} onChange={(e) => setStep(i, { body_template: e.target.value })} aria-label={`Step ${i + 1} body`} />
            </div>
            <div className="rounded-md bg-muted p-3 text-sm" data-testid="step-preview">
              <p className="font-medium">{renderTemplate(s.subject_template, { ...SAMPLE, product })}</p>
              <p className="mt-2 whitespace-pre-wrap">{renderTemplate(s.body_template, { ...SAMPLE, product })}</p>
              <p className="mt-2 text-xs text-muted-foreground">-- Unsubscribe: https://…/unsubscribe/…</p>
            </div>
          </CardContent>
        </Card>
      ))}
      {errors.length ? <p className="text-sm text-destructive">Unknown variables: {errors.join(", ")}</p> : null}
      <ErrorText error={save.error} />
      <div className="flex justify-between">
        <Button
          type="button"
          variant="outline"
          disabled={form.steps.length >= 10}
          onClick={() => setForm({ ...form, steps: [...form.steps, { delay_days: 3, subject_template: "Re: {{product}}", body_template: "Hi {{first_name}},\n\n" }] })}
        >
          <Plus /> Add follow-up
        </Button>
        <Button type="submit" disabled={save.isPending || errors.length > 0}>
          Save
        </Button>
      </div>
    </form>
  );
}

function SequenceCard({ s, canWrite, canApprove, onEdit }: { s: Sequence; canWrite: boolean; canApprove: boolean; onEdit: () => void }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ["sequences"] });
  const act = useMutation({ mutationFn: (what: string) => api<Sequence>(`/sequences/${s.id}/${what}`, { method: "POST" }), onSuccess: refresh });
  const enrollments = useQuery({
    queryKey: ["enrollments", s.id],
    queryFn: () => api<Enrollment[]>(`/sequences/${s.id}/enrollments`),
    enabled: open,
  });
  const stop = useMutation({
    mutationFn: (id: string) => api(`/enrollments/${id}/stop`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["enrollments", s.id] }),
  });
  const badge = sequenceBadge(s.status);
  const active = s.enrollment_counts.active ?? 0;
  return (
    <Card data-testid="sequence-card">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>{s.name}</CardTitle>
          <Badge variant={badge.variant}>{badge.label}</Badge>
        </div>
        <CardDescription>
          {s.product_title ?? "No product"} · {s.steps.length} step{s.steps.length === 1 ? "" : "s"} · {active} active · {s.messages_sent} messages
          {s.approved_by_name ? ` · approved by ${s.approved_by_name}` : s.submitted_at ? " · waiting for approval" : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => setOpen(!open)}>
            {open ? "Hide" : "Enrolments"}
          </Button>
          {canWrite ? (
            <Button size="sm" variant="outline" onClick={onEdit}>
              Edit
            </Button>
          ) : null}
          {canWrite && s.status !== "approved" ? (
            <Button size="sm" variant="outline" onClick={() => act.mutate("submit")} disabled={act.isPending}>
              Ask for approval
            </Button>
          ) : null}
          {canApprove && s.status !== "approved" ? (
            <Button size="sm" onClick={() => act.mutate("approve")} disabled={act.isPending}>
              <Check /> Approve sending
            </Button>
          ) : null}
          {(canWrite || canApprove) && s.status === "approved" ? (
            <Button size="sm" variant="outline" onClick={() => act.mutate("pause")} disabled={act.isPending}>
              <Pause /> Pause
            </Button>
          ) : null}
        </div>
        <ErrorText error={act.error ?? stop.error} />
        {open ? (
          enrollments.data?.length ? (
            <Table>
              <THead>
                <TR className="hover:bg-transparent">
                  <TH>Contact</TH>
                  <TH>Company</TH>
                  <TH>Steps sent</TH>
                  <TH>Status</TH>
                  <TH>Next send</TH>
                  <TH />
                </TR>
              </THead>
              <TBody>
                {enrollments.data.map((e) => (
                  <TR key={e.id} data-testid="enrollment-row">
                    <TD dir="auto">
                      {e.contact_name}
                      <div className="text-xs text-muted-foreground">{e.contact_email}</div>
                    </TD>
                    <TD dir="auto">{e.account_name}</TD>
                    <TD>
                      {e.current_step}/{s.steps.length}
                    </TD>
                    <TD>
                      {e.status}
                      {e.stop_reason ? <div className="text-xs text-muted-foreground">{e.stop_reason}</div> : null}
                    </TD>
                    <TD>{e.next_send_at ? formatDateTime(e.next_send_at) : "–"}</TD>
                    <TD>
                      {e.status === "active" && (canWrite || canApprove) ? (
                        <Button size="sm" variant="ghost" onClick={() => stop.mutate(e.id)}>
                          <Ban /> Stop
                        </Button>
                      ) : null}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          ) : (
            <Empty>No enrolments yet. Select leads on the Leads tab and choose Enrol.</Empty>
          )
        ) : null}
      </CardContent>
    </Card>
  );
}

function SequencesTab({ canWrite, canApprove }: { canWrite: boolean; canApprove: boolean }) {
  const qc = useQueryClient();
  const seqs = useQuery({ queryKey: ["sequences"], queryFn: () => api<Sequence[]>("/sequences") });
  const [editing, setEditing] = useState<Sequence | "new" | null>(null);
  return (
    <div className="grid gap-4">
      <div className="flex justify-between gap-2">
        <p className="text-sm text-muted-foreground">A sequence sends nothing until a Director or Admin approves it. Any edit needs a new approval.</p>
        {canWrite ? (
          <Button onClick={() => setEditing("new")}>
            <Plus /> New sequence
          </Button>
        ) : null}
      </div>
      <ErrorText error={seqs.error} />
      {seqs.isLoading ? <Loading /> : null}
      {seqs.data?.length ? (
        seqs.data.map((s) => <SequenceCard key={s.id} s={s} canWrite={canWrite} canApprove={canApprove} onEdit={() => setEditing(s)} />)
      ) : (
        <Empty>No sequences yet.</Empty>
      )}
      <Dialog open={editing !== null} onClose={() => setEditing(null)} title={editing === "new" ? "New sequence" : "Edit sequence"} className="max-w-4xl">
        {editing !== null ? (
          <SequenceEditor
            key={editing === "new" ? "new" : editing.id}
            sequence={editing === "new" ? undefined : editing}
            onDone={() => {
              setEditing(null);
              qc.invalidateQueries({ queryKey: ["sequences"] });
            }}
          />
        ) : null}
      </Dialog>
    </div>
  );
}

// ------------------------------------------------------------------ replies (PL-05) and outbox
function MessagesTab({ direction, canWrite }: { direction: "in" | "out"; canWrite: boolean }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  // The opportunity workspace is Architect Assist; others see the opportunity on the account.
  const oppLink = (m: Message) => (can(me, "architect_assist", "R") ? `/pipeline/${m.opportunity_id}` : `/accounts/${m.account_id}`);
  const [category, setCategory] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["messages", direction, category],
    queryFn: () => api<Page<Message>>("/messages", { query: { direction, category, page_size: 100 } }),
    refetchInterval: (q) => (q.state.data?.items.some((m) => m.ai_status === "pending") ? 4000 : false),
  });
  const recategorise = useMutation({
    mutationFn: ({ id, value }: { id: string; value: string }) => api<Message>(`/messages/${id}`, { method: "PATCH", body: { reply_category: value } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["messages"] }),
  });
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>{direction === "in" ? "Replies inbox" : "Outbox"}</CardTitle>
          {direction === "in" ? (
            <Select className="w-48" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category filter">
              <option value="">All categories</option>
              <option value="uncategorised">Not classified</option>
              {REPLY_CATEGORIES.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </Select>
          ) : null}
        </div>
        <CardDescription>
          {direction === "in"
            ? "Any reply stops the contact's sequences. Interested opens an opportunity for the owner. Suggested answers are drafts: copy, edit and send them yourself."
            : "Every step the sender processed. Simulated messages were not e-mailed (OUTREACH_SENDING_ENABLED=false)."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ErrorText error={list.error ?? recategorise.error} />
        {list.data?.items.length ? (
          <div className="grid gap-2">
            {list.data.items.map((m) => {
              const cat = categoryInfo(m.reply_category);
              return (
                <div key={m.id} className="rounded-md border p-3 text-sm" data-testid="message-row">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button type="button" className="text-left font-medium" onClick={() => setOpen(open === m.id ? null : m.id)} dir="auto">
                      {m.subject || "(no subject)"}
                    </button>
                    <div className="flex items-center gap-2">
                      <Badge variant="outline">{messageStatusLabel(m)}</Badge>
                      {direction === "in" && !m.is_bounce ? <Badge variant={cat.variant}>{cat.label}</Badge> : null}
                    </div>
                  </div>
                  <p className="text-xs text-muted-foreground" dir="auto">
                    {direction === "in" ? `From ${m.contact_name ?? m.from_email}` : `To ${m.contact_name} <${m.to_email}>`}
                    {m.account_name ? ` · ${m.account_name}` : ""} · {m.sequence_name} {m.step_no ? `step ${m.step_no}` : ""} · {formatDateTime(m.sent_at)}
                  </p>
                  {open === m.id || direction === "in" ? (
                    <p className="mt-2 whitespace-pre-wrap" dir="auto" data-testid="message-body">
                      {m.body}
                    </p>
                  ) : null}
                  {m.error ? <p className="text-xs text-destructive">{m.error}</p> : null}
                  {direction === "in" && !m.is_bounce ? (
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {canWrite ? (
                        <Select
                          className="w-44"
                          value={m.reply_category ?? ""}
                          onChange={(e) => e.target.value && recategorise.mutate({ id: m.id, value: e.target.value })}
                          aria-label="Reply category"
                        >
                          <option value="">Set category…</option>
                          {REPLY_CATEGORIES.map((c) => (
                            <option key={c.value} value={c.value}>
                              {c.label}
                            </option>
                          ))}
                        </Select>
                      ) : null}
                      {m.category_set_by ? <span className="text-xs text-muted-foreground">by {m.category_set_by === "ai" ? "AI" : "a person"}</span> : null}
                      {m.ai_status === "pending" ? <Badge variant="ai">Classifying…</Badge> : null}
                      <AIProblemNote status={m.ai_status} error={m.ai_error} className="text-xs text-muted-foreground" />
                      {m.opportunity_id ? (
                        <Button asChild size="sm" variant="outline">
                          <Link href={oppLink(m)}>
                            <ExternalLink /> Opportunity
                          </Link>
                        </Button>
                      ) : null}
                    </div>
                  ) : null}
                  {m.suggested_reply ? (
                    <div className="mt-2 rounded-md bg-muted p-2">
                      <p className="text-xs font-medium">Suggested answer (draft, not sent)</p>
                      <p className="whitespace-pre-wrap" dir="auto">
                        {m.suggested_reply}
                      </p>
                      <CopyButton text={m.suggested_reply} />
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        ) : (
          <Empty>{direction === "in" ? "No replies yet." : "Nothing sent or simulated yet."}</Empty>
        )}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ suppression (PL-06)
function SuppressionTab({ canWrite }: { canWrite: boolean }) {
  const qc = useQueryClient();
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  const list = useQuery({ queryKey: ["suppression"], queryFn: () => api<Page<Suppression>>("/suppression", { query: { page_size: 100 } }) });
  const refresh = () => qc.invalidateQueries({ queryKey: ["suppression"] });
  const add = useMutation({
    mutationFn: () => {
      const v = value.trim();
      return api("/suppression", { body: v.includes("@") && !v.startsWith("@") ? { email: v, note } : { domain: v, note } });
    },
    onSuccess: () => {
      setValue("");
      setNote("");
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: (id: string) => api(`/suppression/${id}`, { method: "DELETE" }), onSuccess: refresh });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Suppression list</CardTitle>
        <CardDescription>Every sequence skips these addresses and domains. Unsubscribes and bounces are added automatically and stay on the list.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {canWrite ? (
          <form
            className="grid gap-2 md:grid-cols-[1fr_1fr_auto]"
            onSubmit={(e) => {
              e.preventDefault();
              add.mutate();
            }}
          >
            <Input value={value} onChange={(e) => setValue(e.target.value)} placeholder="person@company.com or company.com" aria-label="Address or domain" required />
            <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why (optional)" aria-label="Note" />
            <Button type="submit" disabled={add.isPending}>
              <Ban /> Suppress
            </Button>
          </form>
        ) : null}
        <ErrorText error={add.error ?? remove.error} />
        {list.data?.items.length ? (
          <Table>
            <THead>
              <TR className="hover:bg-transparent">
                <TH>Address or domain</TH>
                <TH>Reason</TH>
                <TH>Note</TH>
                <TH>Added</TH>
                <TH />
              </TR>
            </THead>
            <TBody>
              {list.data.items.map((s) => (
                <TR key={s.id} data-testid="suppression-row">
                  <TD>{s.email ?? `*@${s.domain}`}</TD>
                  <TD>{s.reason}</TD>
                  <TD>{s.note}</TD>
                  <TD>{formatDateTime(s.added_at)}</TD>
                  <TD>
                    {canWrite && ["manual", "do_not_contact"].includes(s.reason) ? (
                      <Button size="sm" variant="ghost" onClick={() => remove.mutate(s.id)}>
                        Remove
                      </Button>
                    ) : null}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        ) : (
          <Empty>The list is empty.</Empty>
        )}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ products (PL-01)
function IcpForm({ product, canWrite }: { product: Product; canWrite: boolean }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({
    sectors: product.icp.sectors.join(", "),
    account_types: product.icp.account_types.join(", "),
    cities: product.icp.cities.join(", "),
    keywords: product.icp.keywords.join(", "),
    notes: product.icp.notes,
  });
  const save = useMutation({
    mutationFn: () =>
      api<Product>(`/products/${product.id}/icp`, {
        method: "PUT",
        body: {
          sectors: splitList(form.sectors),
          account_types: splitList(form.account_types),
          cities: splitList(form.cities),
          keywords: splitList(form.keywords),
          notes: form.notes,
        },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["products"] }),
  });
  const fields = [
    ["sectors", "Sectors (slugs)"],
    ["account_types", "Account types (slugs)"],
    ["cities", "Cities"],
    ["keywords", "Keywords"],
  ] as const;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{product.title}</CardTitle>
        <CardDescription>
          {product.lead_count} leads · {product.summary.slice(0, 160)}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 md:grid-cols-2">
        {fields.map(([key, label]) => (
          <Field key={key} label={label} hint="Comma-separated">
            <Input value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} disabled={!canWrite} />
          </Field>
        ))}
        <Field label="Notes">
          <Textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} disabled={!canWrite} />
        </Field>
        <ErrorText error={save.error} />
        {canWrite ? (
          <div className="flex items-end justify-end">
            <Button onClick={() => save.mutate()} disabled={save.isPending}>
              Save ICP
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function ProductsTab({ canWrite }: { canWrite: boolean }) {
  const products = useProducts();
  return (
    <div className="grid gap-4">
      <p className="text-sm text-muted-foreground">
        Products come from the knowledge base (type Product). The ideal customer profile gives each lead a fit score: the share of these rules the company matches.
      </p>
      <ErrorText error={products.error} />
      {products.data?.length ? (
        products.data.map((p) => <IcpForm key={p.id} product={p} canWrite={canWrite} />)
      ) : (
        <Empty>No products yet. Add a Product item in the knowledge base.</Empty>
      )}
    </div>
  );
}

function ProductLane() {
  const { data: me } = useMe();
  const router = useRouter();
  const tab = useSearchParams().get("tab") ?? "leads";
  const canWrite = can(me, "product_lane", "W");
  const canApprove = can(me, "product_lane", "A");
  return (
    <>
      <PageHeader
        title="Product Lane"
        description="Lead lists, e-mail sequences with approval, replies and the suppression list for NovuLabs products."
        actions={
          <>
            <ExportButton entity="product_leads" label="Leads CSV" />
            <ExportButton entity="outreach_messages" label="Messages CSV" />
            <ExportButton entity="suppression" label="Suppression CSV" />
          </>
        }
      />
      <SendingBanner />
      <div className="mb-4 flex flex-wrap gap-1" role="tablist">
        {TABS.map((t) => (
          <Button key={t.value} role="tab" aria-selected={tab === t.value} variant={tab === t.value ? "default" : "ghost"} size="sm" onClick={() => router.replace(`/product-lane?tab=${t.value}`)}>
            {t.label}
          </Button>
        ))}
      </div>
      {tab === "leads" ? <LeadsTab canWrite={canWrite} /> : null}
      {tab === "sequences" ? <SequencesTab canWrite={canWrite} canApprove={canApprove} /> : null}
      {tab === "replies" ? <MessagesTab direction="in" canWrite={canWrite} /> : null}
      {tab === "outbox" ? <MessagesTab direction="out" canWrite={canWrite} /> : null}
      {tab === "suppression" ? <SuppressionTab canWrite={canWrite} /> : null}
      {tab === "products" ? <ProductsTab canWrite={canWrite} /> : null}
    </>
  );
}

// Product Lane (PL-01..PL-07).
export default function ProductLanePage() {
  return (
    <Suspense fallback={<Loading />}>
      <ProductLane />
    </Suspense>
  );
}
