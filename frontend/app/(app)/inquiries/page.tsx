"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, PhoneCall, Plus, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ExportButton } from "@/components/export-button";
import { BriefView, ReplyDraft } from "@/components/assist";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { aiStepLabel, channelLabel, INQUIRY_CHANNELS, INQUIRY_STATUSES, type Inquiry } from "@/lib/assist";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { formatElapsed, leadElapsed, SLOW_LEAD_MINUTES } from "@/lib/pilot";
import { formatDateTime } from "@/lib/utils";

type Page<T> = { items: T[]; total: number; page: number; page_size: number };
type Architect = { id: string; name: string; workload: number };

function NewInquiry({ onDone }: { onDone: (i: Inquiry) => void }) {
  const [form, setForm] = useState({ channel: "whatsapp_manual", name: "", phone: "", email: "", company: "", website: "", message: "" });
  const create = useMutation({
    mutationFn: () =>
      api<Inquiry>("/inquiries", {
        body: Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" ? null : v])),
      }),
    onSuccess: onDone,
  });
  const set = (patch: Partial<typeof form>) => setForm({ ...form, ...patch });
  return (
    <form
      className="grid gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <Field label="Channel">
        <Select value={form.channel} onChange={(e) => set({ channel: e.target.value })}>
          {INQUIRY_CHANNELS.filter((c) => c.value !== "web_form").map((c) => (
            <option key={c.value} value={c.value}>
              {c.label}
            </option>
          ))}
        </Select>
      </Field>
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Name">
          <Input value={form.name} onChange={(e) => set({ name: e.target.value })} dir="auto" />
        </Field>
        <Field label="Company">
          <Input value={form.company} onChange={(e) => set({ company: e.target.value })} dir="auto" />
        </Field>
        <Field label="Phone">
          <Input value={form.phone} onChange={(e) => set({ phone: e.target.value })} />
        </Field>
        <Field label="E-mail">
          <Input type="email" value={form.email} onChange={(e) => set({ email: e.target.value })} />
        </Field>
      </div>
      <Field label="Website" hint="Optional. Read for the research brief (public pages only).">
        <Input value={form.website} onChange={(e) => set({ website: e.target.value })} placeholder="https://" />
      </Field>
      <Field label="What they asked for">
        <Textarea rows={4} value={form.message} onChange={(e) => set({ message: e.target.value })} />
      </Field>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Save inquiry
        </Button>
      </div>
    </form>
  );
}

// Speed to lead (ENG-05): time to first contact, or how long the lead has waited so far.
function ContactTime({ inquiry }: { inquiry: Inquiry }) {
  const wait = leadElapsed(inquiry.received_at, inquiry.first_contact_at);
  if (wait.contacted) return <Badge variant="success">{formatElapsed(wait.minutes)}</Badge>;
  if (inquiry.status === "closed") return <span className="text-muted-foreground">—</span>;
  return (
    <Badge variant={wait.minutes > SLOW_LEAD_MINUTES ? "destructive" : "warning"} title="Waiting, not contacted yet">
      Waiting {formatElapsed(wait.minutes)}
    </Badge>
  );
}

function InquiryDetail({ inquiry, canWrite }: { inquiry: Inquiry; canWrite: boolean }) {
  const qc = useQueryClient();
  const architects = useQuery({ queryKey: ["architects"], queryFn: () => api<Architect[]>("/inquiries/architects") });
  const refresh = () => qc.invalidateQueries({ queryKey: ["inquiries"] });
  const patch = useMutation({
    mutationFn: (body: Record<string, string>) => api<Inquiry>(`/inquiries/${inquiry.id}`, { method: "PATCH", body }),
    onSuccess: refresh,
  });
  const rerun = useMutation({
    mutationFn: () => api<Inquiry>(`/inquiries/${inquiry.id}/brief`, { method: "POST" }),
    onSuccess: refresh,
  });
  // ENG-05: the first press stores the time; pressing again changes nothing.
  const contact = useMutation({
    mutationFn: () => api<Inquiry>(`/inquiries/${inquiry.id}/first-contact`, { method: "POST", body: {} }),
    onSuccess: refresh,
  });
  const wait = leadElapsed(inquiry.received_at, inquiry.first_contact_at);
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="grid content-start gap-3 text-sm">
        <p className="whitespace-pre-wrap" dir="auto">
          {inquiry.message || "(no message)"}
        </p>
        <p className="text-xs text-muted-foreground">
          {[inquiry.email, inquiry.phone, inquiry.website].filter(Boolean).join(" · ")}
        </p>
        {inquiry.routing_reason ? <p className="text-xs text-muted-foreground">Routing: {inquiry.routing_reason}</p> : null}
        {canWrite ? (
          <div className="grid gap-2 md:grid-cols-2">
            <Field label="Architect">
              <Select
                value={inquiry.assigned_architect_id ?? ""}
                onChange={(e) => e.target.value && patch.mutate({ assigned_architect_id: e.target.value })}
              >
                <option value="">Not assigned</option>
                {architects.data?.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} ({a.workload} open)
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Status">
              <Select value={inquiry.status} onChange={(e) => patch.mutate({ status: e.target.value })}>
                {INQUIRY_STATUSES.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
        ) : null}
        <ErrorText error={patch.error ?? rerun.error ?? contact.error} />
        <div className="flex flex-wrap items-center gap-2">
          {wait.contacted ? (
            <p className="text-sm" data-testid="first-contact-done">
              First contact made after <strong>{formatElapsed(wait.minutes)}</strong>
              {inquiry.first_contact_by_name ? ` by ${inquiry.first_contact_by_name}` : ""} (
              {formatDateTime(inquiry.first_contact_at)}).
            </p>
          ) : canWrite ? (
            <Button size="sm" onClick={() => contact.mutate()} disabled={contact.isPending}>
              <PhoneCall /> First contact made
            </Button>
          ) : (
            <p className="text-sm text-muted-foreground">Not contacted yet.</p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {inquiry.opportunity_id ? (
            <Button asChild size="sm">
              <Link href={`/pipeline/${inquiry.opportunity_id}`}>
                <ExternalLink /> Open workspace
              </Link>
            </Button>
          ) : null}
          {inquiry.account_id ? (
            <Button asChild size="sm" variant="outline">
              <Link href={`/accounts/${inquiry.account_id}`}>Account</Link>
            </Button>
          ) : null}
          {canWrite ? (
            <Button size="sm" variant="outline" onClick={() => rerun.mutate()} disabled={rerun.isPending}>
              <RefreshCw /> Redo brief
            </Button>
          ) : null}
        </div>
        <ReplyDraft inquiryId={inquiry.id} />
      </div>
      <BriefView brief={inquiry.brief} status={inquiry.brief_status} error={inquiry.brief_error} />
    </div>
  );
}

// Inquiries (AA-01..AA-03): website form, info@ mailbox and manual WhatsApp/phone entries.
export default function InquiriesPage() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const canWrite = can(me, "architect_assist", "W");
  const [filters, setFilters] = useState({ q: "", status: "", channel: "", mine: false });
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const list = useQuery({
    queryKey: ["inquiries", filters],
    queryFn: () => api<Page<Inquiry>>("/inquiries", { query: { ...filters, mine: filters.mine || undefined, page_size: 50 } }),
    placeholderData: (prev) => prev,
    refetchInterval: (q) => (q.state.data?.items.some((i) => ["pending", "running"].includes(i.brief_status)) ? 5000 : false),
  });
  const set = (patch: Partial<typeof filters>) => setFilters({ ...filters, ...patch });
  return (
    <>
      <PageHeader
        title="Inquiries"
        description="New leads from the website form, the info@ mailbox and WhatsApp or phone. Each one gets an account, a contact, a Lead opportunity, an architect and a research brief."
        actions={
          <>
            <ExportButton entity="inquiries" query={{ q: filters.q, status: filters.status }} />
            {canWrite ? (
            <Button onClick={() => setAdding(true)}>
              <Plus /> Log inquiry
            </Button>
          ) : null}
          </>
        }
      />
      <Card className="mb-4">
        <CardContent className="grid gap-3 pt-5 md:grid-cols-4">
          <Input value={filters.q} onChange={(e) => set({ q: e.target.value })} placeholder="Search name, company, e-mail…" aria-label="Search inquiries" dir="auto" />
          <Select value={filters.status} onChange={(e) => set({ status: e.target.value })} aria-label="Status">
            <option value="">All statuses</option>
            {INQUIRY_STATUSES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </Select>
          <Select value={filters.channel} onChange={(e) => set({ channel: e.target.value })} aria-label="Channel">
            <option value="">All channels</option>
            {INQUIRY_CHANNELS.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </Select>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={filters.mine} onChange={(e) => set({ mine: e.target.checked })} /> Assigned to me
          </label>
        </CardContent>
      </Card>
      <ErrorText error={list.error} />
      {list.isLoading ? <Loading /> : null}
      <Card>
        <CardHeader>
          <CardTitle>{list.data?.total ?? 0} inquiries</CardTitle>
          <CardDescription>Newest first. Click a row for the brief and the reply draft.</CardDescription>
        </CardHeader>
        <CardContent>
          {list.data?.items.length ? (
            <Table>
              <THead>
                <TR className="hover:bg-transparent">
                  <TH>Received</TH>
                  <TH>Contact</TH>
                  <TH>From</TH>
                  <TH>Account</TH>
                  <TH>Channel</TH>
                  <TH>Architect</TH>
                  <TH>Brief</TH>
                  <TH>Status</TH>
                </TR>
              </THead>
              <TBody>
                {list.data.items.map((i) => {
                  const step = aiStepLabel(i.brief_status);
                  return [
                    <TR key={i.id} className="cursor-pointer" onClick={() => setOpen(open === i.id ? null : i.id)} data-testid="inquiry-row">
                      <TD>{formatDateTime(i.received_at)}</TD>
                      <TD>
                        <ContactTime inquiry={i} />
                      </TD>
                      <TD dir="auto">{i.name ?? i.email ?? i.phone}</TD>
                      <TD dir="auto">{i.account_name}</TD>
                      <TD>{channelLabel(i.channel)}</TD>
                      <TD>{i.architect_name ?? <span className="text-muted-foreground">Unassigned</span>}</TD>
                      <TD>
                        <Badge variant={step.variant}>{step.label}</Badge>
                      </TD>
                      <TD>{INQUIRY_STATUSES.find((s) => s.value === i.status)?.label ?? i.status}</TD>
                    </TR>,
                    open === i.id ? (
                      <TR key={`${i.id}-detail`} className="hover:bg-transparent">
                        <TD colSpan={8}>
                          <InquiryDetail inquiry={i} canWrite={canWrite} />
                        </TD>
                      </TR>
                    ) : null,
                  ];
                })}
              </TBody>
            </Table>
          ) : (
            <Empty>No inquiries yet.</Empty>
          )}
        </CardContent>
      </Card>
      <Dialog open={adding} onClose={() => setAdding(false)} title="Log a WhatsApp or phone inquiry">
        <NewInquiry
          onDone={(i) => {
            setAdding(false);
            setOpen(i.id);
            qc.invalidateQueries({ queryKey: ["inquiries"] });
          }}
        />
      </Dialog>
    </>
  );
}
