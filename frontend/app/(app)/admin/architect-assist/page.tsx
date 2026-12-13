"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, RotateCcw, Trash2, Upload } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import type { Holiday, TemplateInfo } from "@/lib/assist";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { formatDate } from "@/lib/utils";

type AssistSettings = {
  sla_business_days: number;
  sla_alert_days: number[];
  weekend_days: number[];
  nda_signatory: string;
  nda_term_years: number;
  proposal_currency: string;
  proposal_validity_days: number;
};
type SettingsResponse = { values: { architect_assist: AssistSettings } };

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const TEMPLATE_LABELS = { nda: "NDA", proposal: "Proposal" } as const;

function Holidays({ canWrite }: { canWrite: boolean }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ date: "", name: "" });
  const list = useQuery({ queryKey: ["holidays"], queryFn: () => api<Holiday[]>("/holidays") });
  const add = useMutation({
    mutationFn: () => api<Holiday>("/holidays", { body: form }),
    onSuccess: () => {
      setForm({ date: "", name: "" });
      qc.invalidateQueries({ queryKey: ["holidays"] });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/holidays/${id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["holidays"] }),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Holidays</CardTitle>
        <CardDescription>Public holidays are not business days for the proposal SLA (AA-08). Add Eid dates once they are announced.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {list.isLoading ? <Loading /> : null}
        {list.data?.length ? (
          <Table>
            <THead>
              <TR className="hover:bg-transparent">
                <TH>Date</TH>
                <TH>Holiday</TH>
                <TH />
              </TR>
            </THead>
            <TBody>
              {list.data.map((h) => (
                <TR key={h.id}>
                  <TD>{formatDate(h.date)}</TD>
                  <TD>{h.name}</TD>
                  <TD className="text-right">
                    {canWrite ? (
                      <Button size="icon" variant="ghost" aria-label={`Remove ${h.name}`} onClick={() => remove.mutate(h.id)}>
                        <Trash2 />
                      </Button>
                    ) : null}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        ) : (
          <Empty>No holidays yet.</Empty>
        )}
        {canWrite ? (
          <form
            className="grid gap-2 md:grid-cols-[10rem_1fr_auto] md:items-end"
            onSubmit={(e) => {
              e.preventDefault();
              add.mutate();
            }}
          >
            <Field label="Date">
              <Input type="date" required value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} />
            </Field>
            <Field label="Name">
              <Input required minLength={2} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </Field>
            <Button type="submit" disabled={add.isPending}>
              Add
            </Button>
          </form>
        ) : null}
        <ErrorText error={add.error ?? remove.error} />
      </CardContent>
    </Card>
  );
}

function Templates({ canWrite }: { canWrite: boolean }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["assist-templates"], queryFn: () => api<TemplateInfo[]>("/architect-assist/templates") });
  const upload = useMutation({
    mutationFn: ({ kind, file }: { kind: string; file: File }) => {
      const form = new FormData();
      form.append("file", file);
      return api<TemplateInfo>(`/architect-assist/templates/${kind}`, { form });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assist-templates"] }),
  });
  const reset = useMutation({
    mutationFn: (kind: string) => api<TemplateInfo>(`/architect-assist/templates/${kind}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assist-templates"] }),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Document templates</CardTitle>
        <CardDescription>
          The built-in NDA and proposal templates are samples marked [TO CONFIRM]. Download one, put NovuLabs&apos; approved text and branding in Word, keep
          the {"{{ field }}"} tags, and upload it. A template that does not fill correctly is refused.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {list.data?.map((t) => (
          <div key={t.kind} className="flex flex-wrap items-center gap-2 rounded-md border border-border p-3 text-sm">
            <span className="w-24 font-medium">{TEMPLATE_LABELS[t.kind]}</span>
            <Badge variant={t.custom ? "success" : "warning"}>{t.custom ? `Uploaded: ${t.filename}` : "Built-in sample"}</Badge>
            <Button size="sm" variant="outline" asChild>
              <a href={`/api/v1/architect-assist/templates/${t.kind}/download`}>
                <Download /> Download
              </a>
            </Button>
            {canWrite ? (
              <>
                <label className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-border px-3 py-1 text-xs hover:bg-muted">
                  <Upload className="size-4" /> Upload DOCX
                  <input
                    type="file"
                    accept=".docx"
                    className="sr-only"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) upload.mutate({ kind: t.kind, file: f });
                    }}
                  />
                </label>
                {t.custom ? (
                  <Button size="sm" variant="ghost" onClick={() => reset.mutate(t.kind)}>
                    <RotateCcw /> Use built-in
                  </Button>
                ) : null}
              </>
            ) : null}
          </div>
        ))}
        <ErrorText error={list.error ?? upload.error ?? reset.error} />
      </CardContent>
    </Card>
  );
}

function SlaSettings({ value, canWrite }: { value: AssistSettings; canWrite: boolean }) {
  const qc = useQueryClient();
  const [v, setV] = useState({
    sla_business_days: String(value.sla_business_days),
    sla_alert_days: value.sla_alert_days.join(", "),
    weekend_days: value.weekend_days,
    nda_signatory: value.nda_signatory,
    nda_term_years: String(value.nda_term_years),
    proposal_currency: value.proposal_currency,
    proposal_validity_days: String(value.proposal_validity_days),
  });
  const save = useMutation({
    mutationFn: () =>
      api<SettingsResponse>("/settings", {
        method: "PATCH",
        body: {
          architect_assist: {
            sla_business_days: Number(v.sla_business_days),
            sla_alert_days: v.sla_alert_days
              .split(",")
              .map((d) => Number(d.trim()))
              .filter((d) => Number.isInteger(d) && d > 0),
            weekend_days: v.weekend_days,
            nda_signatory: v.nda_signatory,
            nda_term_years: Number(v.nda_term_years),
            proposal_currency: v.proposal_currency,
            proposal_validity_days: Number(v.proposal_validity_days),
          },
        },
      }),
    onSuccess: (data) => qc.setQueryData(["settings"], data),
  });
  const toggleDay = (d: number) =>
    setV({ ...v, weekend_days: v.weekend_days.includes(d) ? v.weekend_days.filter((x) => x !== d) : [...v.weekend_days, d].sort() });
  return (
    <Card>
      <CardHeader>
        <CardTitle>SLA, NDA and proposal settings</CardTitle>
        <CardDescription>Proposal due N business days after the discovery call, with alerts on the given days.</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <fieldset disabled={!canWrite} className="grid gap-4">
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="SLA (business days)">
                <Input type="number" min={1} max={30} value={v.sla_business_days} onChange={(e) => setV({ ...v, sla_business_days: e.target.value })} />
              </Field>
              <Field label="Alert on business days" hint="Comma separated, e.g. 3, 4">
                <Input value={v.sla_alert_days} onChange={(e) => setV({ ...v, sla_alert_days: e.target.value })} />
              </Field>
            </div>
            <div>
              <p className="mb-2 text-sm font-medium">Weekend days</p>
              <div className="flex flex-wrap gap-3 text-sm">
                {DAYS.map((d, i) => (
                  <label key={d} className="flex items-center gap-1">
                    <input type="checkbox" checked={v.weekend_days.includes(i)} onChange={() => toggleDay(i)} /> {d}
                  </label>
                ))}
              </div>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="NDA signatory for NovuLabs" hint="Name, title">
                <Input value={v.nda_signatory} onChange={(e) => setV({ ...v, nda_signatory: e.target.value })} />
              </Field>
              <Field label="NDA term (years)">
                <Input type="number" min={1} max={10} value={v.nda_term_years} onChange={(e) => setV({ ...v, nda_term_years: e.target.value })} />
              </Field>
              <Field label="Proposal currency" hint="Rates come from the rate card in this currency">
                <Select value={v.proposal_currency} onChange={(e) => setV({ ...v, proposal_currency: e.target.value })}>
                  <option value="PKR">PKR</option>
                  <option value="USD">USD</option>
                </Select>
              </Field>
              <Field label="Proposal valid for (days)">
                <Input type="number" min={1} max={365} value={v.proposal_validity_days} onChange={(e) => setV({ ...v, proposal_validity_days: e.target.value })} />
              </Field>
            </div>
          </fieldset>
          <ErrorText error={save.error} />
          {canWrite ? (
            <div className="flex items-center justify-end gap-2">
              {save.isSuccess ? <Badge variant="success">Saved</Badge> : null}
              <Button type="submit" disabled={save.isPending}>
                Save
              </Button>
            </div>
          ) : null}
        </form>
      </CardContent>
    </Card>
  );
}

// Admin -> Architect Assist: holidays (AA-08), NDA and proposal templates (AA-04, AA-06), SLA settings.
export default function ArchitectAssistAdminPage() {
  const { data: me } = useMe();
  const canWrite = can(me, "settings", "W");
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api<SettingsResponse>("/settings") });
  return (
    <>
      <PageHeader title="Architect Assist" description="Holidays for the proposal SLA, document templates and proposal settings." />
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="grid content-start gap-6">
          <Templates canWrite={canWrite} />
          {settings.data ? <SlaSettings value={settings.data.values.architect_assist} canWrite={canWrite} /> : <ErrorText error={settings.error} />}
        </div>
        <Holidays canWrite={canWrite} />
      </div>
    </>
  );
}
