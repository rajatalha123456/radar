"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, ExternalLink, Pencil, RefreshCw, UserCheck } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { AIBadge, AIStatusBadge, DaysLeftBadge, ScoreBadge, StageBadge } from "@/components/tender-badges";
import { AwardPanel, ChecklistPanel, GoNoGoPanel, ScorePanel, TimelinePanel } from "@/components/tender-panels";
import { SectorBadges, SectorPicker } from "@/components/sector-picker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { AIProblemNote, ErrorText, Loading } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { fileUrl, formatMoney, humanize, pktLocalToIso, STAGES, type Tender } from "@/lib/tenders";
import { formatDateTime } from "@/lib/utils";

// ISO date-time -> value for <input type="datetime-local"> in Pakistan time.
function toPktLocal(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(new Date(iso).getTime() + 5 * 3_600_000);
  return d.toISOString().slice(0, 16);
}

const lines = (text: string) =>
  text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

function EditForm({ tender, onDone }: { tender: Tender; onDone: (t: Tender) => void }) {
  const [v, setV] = useState({
    title: tender.title,
    agency_name: tender.agency_name ?? "",
    reference_no: tender.reference_no ?? "",
    sectors: tender.sector_tags.map((t) => t.slug),
    category: tender.category ?? "",
    closing_at: toPktLocal(tender.closing_at),
    opening_at: toPktLocal(tender.opening_at),
    tender_fee: tender.tender_fee ?? "",
    bid_security: tender.bid_security ?? "",
    bid_security_note: tender.bid_security_note ?? "",
    method: tender.method ?? "",
    location: tender.location ?? "",
    eligibility: tender.eligibility.join("\n"),
    required_docs: tender.required_docs.join("\n"),
  });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const save = useMutation({
    mutationFn: () => {
      // Send only what changed, so untouched AI values keep their badge.
      const next: Record<string, unknown> = {
        title: v.title,
        agency_name: v.agency_name || null,
        reference_no: v.reference_no || null,
        sectors: [...v.sectors].sort(),
        category: v.category || null,
        closing_at: pktLocalToIso(v.closing_at) ?? null,
        opening_at: pktLocalToIso(v.opening_at) ?? null,
        tender_fee: v.tender_fee === "" ? null : v.tender_fee,
        bid_security: v.bid_security === "" ? null : v.bid_security,
        bid_security_note: v.bid_security_note || null,
        method: v.method || null,
        location: v.location || null,
        eligibility: lines(v.eligibility),
        required_docs: lines(v.required_docs),
      };
      const before: Record<string, unknown> = {
        title: tender.title,
        agency_name: tender.agency_name,
        reference_no: tender.reference_no,
        sectors: tender.sector_tags.map((t) => t.slug).sort(),
        category: tender.category,
        closing_at: tender.closing_at ? pktLocalToIso(toPktLocal(tender.closing_at)) : null,
        opening_at: tender.opening_at ? pktLocalToIso(toPktLocal(tender.opening_at)) : null,
        tender_fee: tender.tender_fee,
        bid_security: tender.bid_security,
        bid_security_note: tender.bid_security_note,
        method: tender.method,
        location: tender.location,
        eligibility: tender.eligibility,
        required_docs: tender.required_docs,
      };
      const body = Object.fromEntries(
        Object.entries(next).filter(([k, val]) => JSON.stringify(val) !== JSON.stringify(before[k])),
      );
      return api<Tender>(`/tenders/${tender.id}`, { method: "PATCH", body });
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
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Sectors</span>
        <SectorPicker value={v.sectors} onChange={(sectors) => set({ sectors })} />
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Procuring agency">
          <Input value={v.agency_name} onChange={(e) => set({ agency_name: e.target.value })} dir="auto" />
        </Field>
        <Field label="Reference no.">
          <Input value={v.reference_no} onChange={(e) => set({ reference_no: e.target.value })} />
        </Field>
        <Field label="Category">
          <Input value={v.category} onChange={(e) => set({ category: e.target.value })} />
        </Field>
        <Field label="Closing (Pakistan time)">
          <Input type="datetime-local" value={v.closing_at} onChange={(e) => set({ closing_at: e.target.value })} />
        </Field>
        <Field label="Bid opening (Pakistan time)">
          <Input type="datetime-local" value={v.opening_at} onChange={(e) => set({ opening_at: e.target.value })} />
        </Field>
        <Field label={`Tender fee (${tender.currency})`}>
          <Input type="number" min={0} step="0.01" value={v.tender_fee} onChange={(e) => set({ tender_fee: e.target.value })} />
        </Field>
        <Field label={`Bid security (${tender.currency})`}>
          <Input type="number" min={0} step="0.01" value={v.bid_security} onChange={(e) => set({ bid_security: e.target.value })} />
        </Field>
        <Field label="Bid security note (when it is a percentage or rule, not an amount)">
          <Input value={v.bid_security_note} maxLength={300} onChange={(e) => set({ bid_security_note: e.target.value })} />
        </Field>
        <Field label="Procurement method">
          <Input value={v.method} onChange={(e) => set({ method: e.target.value })} />
        </Field>
        <Field label="Location">
          <Input value={v.location} onChange={(e) => set({ location: e.target.value })} />
        </Field>
      </div>
      <Field label="Eligibility criteria" hint="One per line.">
        <Textarea value={v.eligibility} onChange={(e) => set({ eligibility: e.target.value })} rows={4} />
      </Field>
      <Field label="Required documents" hint="One per line.">
        <Textarea value={v.required_docs} onChange={(e) => set({ required_docs: e.target.value })} rows={4} />
      </Field>
      <ErrorText error={save.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save"}
        </Button>
      </div>
    </form>
  );
}

function StageForm({ tender, onDone }: { tender: Tender; onDone: (t: Tender) => void }) {
  const [stage, setStage] = useState(tender.stage);
  const [reason, setReason] = useState("");
  const change = useMutation({
    mutationFn: () => api<Tender>(`/tenders/${tender.id}/stage`, { method: "POST", body: { stage, reason } }),
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        change.mutate();
      }}
    >
      <Field label="New stage" hint="Moving to Preparing needs a Go decision first.">
        <Select value={stage} onChange={(e) => setStage(e.target.value)}>
          {STAGES.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Reason">
        <Textarea required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} />
      </Field>
      <ErrorText error={change.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={change.isPending || stage === tender.stage}>
          Change stage
        </Button>
      </div>
    </form>
  );
}

function Row({ label, ai, children }: { label: string; ai?: boolean; children: React.ReactNode }) {
  return (
    <>
      <dt className="flex items-center gap-1.5 text-muted-foreground">
        {label} <AIBadge show={!!ai} />
      </dt>
      <dd className="min-w-0 break-words" dir="auto">
        {children}
      </dd>
    </>
  );
}

function ListValue({ items }: { items: string[] }) {
  if (!items.length) return <span className="text-muted-foreground">—</span>;
  return (
    <ul className="list-disc pl-5">
      {items.map((i) => (
        <li key={i}>{i}</li>
      ))}
    </ul>
  );
}

export default function TenderPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [dialog, setDialog] = useState<"edit" | "stage" | null>(null);
  const [showText, setShowText] = useState(false);
  const canWrite = can(me, "tenders", "W");
  const canDecide = can(me, "tenders", "A");

  const query = useQuery({
    queryKey: ["tenders", "item", id],
    queryFn: () => api<Tender>(`/tenders/${id}`),
    // Poll while the AI pipeline or the Go/No-Go check is running.
    refetchInterval: (q) =>
      q.state.data && (q.state.data.ai_status === "pending" || q.state.data.go_no_go_status === "pending") ? 5000 : false,
  });
  const update = (t: Tender) => {
    qc.setQueryData(["tenders", "item", id], t);
    qc.invalidateQueries({ queryKey: ["tenders", "list"] });
    qc.invalidateQueries({ queryKey: ["tenders", "board"] });
    qc.invalidateQueries({ queryKey: ["tenders", id, "events"] });
    setDialog(null);
  };
  const reprocess = useMutation({
    mutationFn: () => api<Tender>(`/tenders/${id}/reprocess`, { method: "POST" }),
    onSuccess: update,
  });
  const assign = useMutation({
    mutationFn: () => api<Tender>(`/tenders/${id}`, { method: "PATCH", body: { owner_id: me?.id } }),
    onSuccess: update,
  });

  if (query.isLoading) return <Loading />;
  if (!query.data) return <ErrorText error={query.error} />;
  const t = query.data;
  const ai = (field: string) => t.ai_fields.includes(field) && !t.corrected_fields.includes(field);
  const contact = Object.entries(t.contact ?? {}).filter(([, v]) => v);

  return (
    <>
      <div className="mb-6 grid gap-3">
        <Link href="/tenders" className="text-sm text-muted-foreground hover:underline">
          ← Tenders
        </Link>
        <h1 className="text-2xl font-semibold tracking-tight" dir="auto">
          {t.title} <AIBadge show={ai("title")} />
        </h1>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <ScoreBadge score={t.score} />
          <DaysLeftBadge days={t.days_left} />
          <StageBadge stage={t.stage} />
          <AIStatusBadge status={t.ai_status} />
          {t.account_id ? (
            <Link href={`/accounts/${t.account_id}`} className="text-primary hover:underline" dir="auto">
              {t.account_name ?? t.agency_name}
            </Link>
          ) : (
            <span dir="auto">{t.agency_name ?? "Unknown agency"}</span>
          )}
          {t.source_name ? <Badge variant="outline">{t.source_name}</Badge> : <Badge variant="outline">{humanize(t.origin)}</Badge>}
          <span className="text-muted-foreground">Owner: {t.owner_name ?? "unassigned"}</span>
        </div>
        {t.ai_status !== "done" ? <AIProblemNote status={t.ai_status} error={t.ai_error} className="text-sm text-warning" /> : null}
        <div className="flex flex-wrap gap-2">
          {t.url ? (
            <Button size="sm" variant="outline" asChild>
              <a href={t.url} target="_blank" rel="noopener noreferrer">
                <ExternalLink /> Open source page
              </a>
            </Button>
          ) : null}
          {canWrite ? (
            <>
              <Button size="sm" variant="outline" onClick={() => setDialog("edit")}>
                <Pencil /> Edit details
              </Button>
              <Button size="sm" variant="outline" onClick={() => setDialog("stage")}>
                Change stage
              </Button>
              {t.owner_id !== me?.id ? (
                <Button size="sm" variant="outline" onClick={() => assign.mutate()} disabled={assign.isPending}>
                  <UserCheck /> Assign to me
                </Button>
              ) : null}
              <Button size="sm" variant="outline" onClick={() => reprocess.mutate()} disabled={reprocess.isPending || t.ai_status === "pending"}>
                <RefreshCw /> Run AI again
              </Button>
            </>
          ) : null}
        </div>
        <ErrorText error={reprocess.error ?? assign.error} />
      </div>

      <div className="grid gap-6 xl:grid-cols-[3fr_2fr]">
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Details</CardTitle>
            </CardHeader>
            <CardContent>
              <dl className="grid grid-cols-[10rem_1fr] gap-x-4 gap-y-2 text-sm">
                <Row label="Agency" ai={ai("agency_name")}>
                  {t.agency_name ?? "—"}
                </Row>
                <Row label="Reference" ai={ai("reference_no")}>
                  {t.reference_no ?? t.external_ref ?? "—"}
                </Row>
                <Row label="Sectors" ai={ai("sector")}>
                  <SectorBadges tags={t.sector_tags} />
                </Row>
                <Row label="Category" ai={ai("category")}>
                  {t.category ?? "—"}
                </Row>
                <Row label="Published" ai={ai("published_at")}>
                  {formatDateTime(t.published_at)}
                </Row>
                <Row label="Closing" ai={ai("closing_at")}>
                  {formatDateTime(t.closing_at)}
                </Row>
                <Row label="Bid opening" ai={ai("opening_at")}>
                  {formatDateTime(t.opening_at)}
                </Row>
                <Row label="Tender fee" ai={ai("tender_fee")}>
                  {formatMoney(t.tender_fee, t.currency)}
                </Row>
                <Row label="Bid security" ai={ai("bid_security") || ai("bid_security_note")}>
                  {t.bid_security !== null ? formatMoney(t.bid_security, t.currency) : (t.bid_security_note ?? "—")}
                  {t.bid_security !== null && t.bid_security_note ? (
                    <div className="text-xs text-muted-foreground">{t.bid_security_note}</div>
                  ) : null}
                </Row>
                <Row label="Method" ai={ai("method")}>
                  {t.method ?? "—"}
                </Row>
                <Row label="Location" ai={ai("location")}>
                  {t.location ?? "—"}
                </Row>
                <Row label="Contact" ai={ai("contact")}>
                  {contact.length ? contact.map(([k, v]) => <div key={k}>{`${humanize(k)}: ${v}`}</div>) : "—"}
                </Row>
                <Row label="Eligibility" ai={ai("eligibility")}>
                  <ListValue items={t.eligibility} />
                </Row>
                <Row label="Required documents" ai={ai("required_docs")}>
                  <ListValue items={t.required_docs} />
                </Row>
              </dl>
              {t.description ? (
                <p className="mt-4 whitespace-pre-line text-sm" dir="auto">
                  {t.description}
                </p>
              ) : null}
            </CardContent>
          </Card>
          <ScorePanel tender={t} onChange={update} canWrite={canWrite} />
          <GoNoGoPanel tender={t} onChange={update} canAssess={canWrite || canDecide} canDecide={canDecide} />
          <ChecklistPanel tender={t} canWrite={canWrite} />
        </div>
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Documents</CardTitle>
            </CardHeader>
            <CardContent className="text-sm">
              {t.files.length === 0 ? (
                <p className="text-muted-foreground">
                  No documents downloaded. They are fetched only for IT-related tenders, or added by upload.
                </p>
              ) : (
                <ul className="grid gap-2">
                  {t.files.map((f) => (
                    <li key={f.id} className="flex items-center justify-between gap-2">
                      <a href={fileUrl(f.file_id)} className="inline-flex min-w-0 items-center gap-1.5 text-primary hover:underline">
                        <Download className="size-3.5 shrink-0" />
                        <span className="truncate">{f.name}</span>
                      </a>
                      <span className="flex shrink-0 gap-1">
                        <Badge variant="secondary">{humanize(f.kind)}</Badge>
                        {f.ocr_used ? <Badge variant="outline">OCR</Badge> : null}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              {t.raw_text ? (
                <div className="mt-4">
                  <Button size="sm" variant="ghost" onClick={() => setShowText(!showText)}>
                    {showText ? "Hide" : "Show"} extracted text ({t.raw_text.length.toLocaleString()} characters)
                  </Button>
                  {showText ? (
                    <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 text-xs" dir="auto">
                      {t.raw_text}
                    </pre>
                  ) : null}
                </div>
              ) : null}
            </CardContent>
          </Card>
          <AwardPanel key={t.award ? "award" : "none"} tender={t} onChange={update} canWrite={canWrite} />
          <TimelinePanel tenderId={t.id} version={`${t.stage}:${t.decision}:${t.score}:${t.award?.winner_name ?? ""}`} />
        </div>
      </div>
      <Dialog open={dialog === "edit"} onClose={() => setDialog(null)} title="Edit tender details" className="max-w-2xl">
        <EditForm tender={t} onDone={update} />
      </Dialog>
      <Dialog open={dialog === "stage"} onClose={() => setDialog(null)} title="Change stage">
        <StageForm tender={t} onDone={update} />
      </Dialog>
    </>
  );
}
