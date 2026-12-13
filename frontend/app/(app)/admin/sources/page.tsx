"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Play, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AccountTypePicker, SectorBadges, SectorPicker } from "@/components/sector-picker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, type JobRun } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import type { Adapter, Source } from "@/lib/tenders";
import { formatDateTime } from "@/lib/utils";

const HEALTH: Record<Source["health"], { label: string; variant: "success" | "warning" | "destructive" | "secondary" | "outline" }> = {
  ok: { label: "Healthy", variant: "success" },
  empty: { label: "No new items", variant: "warning" },
  failed: { label: "Failing", variant: "destructive" },
  never: { label: "Not run yet", variant: "outline" },
  disabled: { label: "Disabled", variant: "secondary" },
};

type Module = "tender" | "regulatory" | "account_list" | "signal";

const MODULES: { value: Module; label: string; description: string; adapter: string }[] = [
  { value: "tender", label: "Tender portals", description: "Procurement portals the crawler reads for tenders.", adapter: "generic_table" },
  {
    value: "regulatory",
    label: "Regulators",
    description: "Regulator circulars and notices. Items inherit the source's sectors; affected account types fall back to the source's list.",
    adapter: "generic_regulatory",
  },
  { value: "account_list", label: "Account lists", description: "Public lists of licensed institutions, imported as accounts.", adapter: "generic_account_list" },
  {
    value: "signal",
    label: "Signal sources",
    description: "Public news feeds, job boards and directories. Enable only sites whose terms allow automated reading, and no LinkedIn.",
    adapter: "generic_rss",
  },
];

// Default schedules (D-78 and Section 6.10); leave the field empty to use them.
const DEFAULT_CRON: Record<Module, string> = {
  tender: "0 9-18 * * 1-6; 0 6,14 * * 0",
  regulatory: "0 7 * * *",
  account_list: "0 5 * * 1",
  signal: "0 8,16 * * *",
};

const REGULATORY_EXAMPLE = JSON.stringify(
  {
    regulator: "DRAP",
    list_url: "/notices",
    row_selector: "table.notices tr",
    fields: { title: "td:nth-child(2)", url: "td:nth-child(2) a::attr(href)", ref_no: "td:nth-child(1)", published_at: "td:nth-child(3)" },
    fetch_detail: true,
    max_items: 30,
  },
  null,
  2,
);

const ACCOUNT_LIST_EXAMPLE = JSON.stringify(
  {
    regulator: "SBP",
    list_url: "/banks",
    row_selector: "table tr",
    fields: { name: "td:nth-child(2)", website: "td:nth-child(3) a::attr(href)", city: "td:nth-child(4)" },
  },
  null,
  2,
);

const TENDER_EXAMPLE = JSON.stringify(
  {
    list_url: "/tenders",
    row_selector: "table.tenders tr",
    required_field: "external_ref",
    required_pattern: "^\\d+$",
    fields: {
      external_ref: "td:nth-child(1)",
      title: "td:nth-child(2)",
      agency_name: "td:nth-child(3)",
      closing_at: "td:nth-child(5)",
    },
    attachments: { advert: "td:nth-child(6) a::attr(href)" },
    max_pages: 3,
  },
  null,
  2,
);

const SIGNAL_EXAMPLE = JSON.stringify(
  {
    feed_url: "/feed/",
    signal_type: "growth",
    source_name: "Example news",
    include_keywords: ["expan*", "launch*", "funding"],
    max_items: 20,
  },
  null,
  2,
);

const EXAMPLES: Record<Module, string> = {
  tender: TENDER_EXAMPLE,
  regulatory: REGULATORY_EXAMPLE,
  account_list: ACCOUNT_LIST_EXAMPLE,
  signal: SIGNAL_EXAMPLE,
};

function SourceForm({
  source,
  module,
  adapters,
  onDone,
}: {
  source?: Source;
  module: Module;
  adapters: Adapter[];
  onDone: () => void;
}) {
  const fallback = MODULES.find((m) => m.value === module)?.adapter ?? "generic_table";
  const [v, setV] = useState({
    name: source?.name ?? "",
    adapter_key: source?.adapter_key ?? (adapters.some((a) => a.key === fallback) ? fallback : (adapters[0]?.key ?? fallback)),
    base_url: source?.base_url ?? "",
    schedule_cron: source?.schedule_cron ?? "",
    sectors: source?.sectors ?? [],
    account_type_slugs: source?.account_type_slugs ?? [],
    rate_limit_seconds: String(source?.rate_limit_seconds ?? 3),
    enabled: source?.enabled ?? true,
    notes: source?.notes ?? "",
    config: source ? JSON.stringify(source.config, null, 2) : EXAMPLES[module],
  });
  const [configError, setConfigError] = useState<string | null>(null);
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const adapter = adapters.find((a) => a.key === v.adapter_key.split(":")[0]);
  const save = useMutation({
    mutationFn: (config: Record<string, unknown>) => {
      const body = {
        name: v.name,
        base_url: v.base_url,
        schedule_cron: v.schedule_cron.trim() || (source ? undefined : null),
        sectors: v.sectors,
        account_type_slugs: v.account_type_slugs,
        rate_limit_seconds: Number(v.rate_limit_seconds),
        enabled: v.enabled,
        notes: v.notes || null,
        config,
      };
      return source
        ? api<Source>(`/sources/${source.id}`, { method: "PATCH", body })
        : api<Source>("/sources", { method: "POST", body: { ...body, adapter_key: v.adapter_key } });
    },
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        try {
          const config = JSON.parse(v.config || "{}") as Record<string, unknown>;
          setConfigError(null);
          save.mutate(config);
        } catch {
          setConfigError("Config is not valid JSON.");
        }
      }}
    >
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Name">
          <Input required minLength={2} value={v.name} onChange={(e) => set({ name: e.target.value })} />
        </Field>
        <Field label="Adapter">
          <Select value={v.adapter_key} disabled={!!source} onChange={(e) => set({ adapter_key: e.target.value })}>
            {source ? <option value={source.adapter_key}>{source.adapter_key}</option> : null}
            {adapters
              .filter((a) => a.module === module)
              .map((a) => (
              <option key={a.key} value={a.key}>
                {a.name} ({a.key})
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <Field label="Base URL" hint="Public pages only. robots.txt is respected.">
        <Input type="url" required value={v.base_url} onChange={(e) => set({ base_url: e.target.value })} />
      </Field>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Schedule (cron, Pakistan time)" hint={`Several crons split by ";". Empty = default: ${DEFAULT_CRON[module]}`}>
          <Input value={v.schedule_cron} placeholder={DEFAULT_CRON[module]} onChange={(e) => set({ schedule_cron: e.target.value })} className="font-mono" />
        </Field>
        <Field label="Seconds between requests" hint="At least 3 (polite crawling).">
          <Input type="number" min={3} max={3600} required value={v.rate_limit_seconds} onChange={(e) => set({ rate_limit_seconds: e.target.value })} />
        </Field>
      </div>
      {module !== "tender" ? (
        <>
          <div className="grid gap-1.5">
            <span className="text-sm font-medium">Sectors this source covers</span>
            <SectorPicker value={v.sectors} onChange={(sectors) => set({ sectors })} label="Source sectors" />
          </div>
          {module !== "signal" ? (
            <div className="grid gap-1.5">
              <span className="text-sm font-medium">{module === "regulatory" ? "Account types it regulates" : "Type of the imported accounts"}</span>
              <AccountTypePicker value={v.account_type_slugs} onChange={(account_type_slugs) => set({ account_type_slugs })} label="Source account types" />
            </div>
          ) : null}
        </>
      ) : null}
      <Field
        label="Config (JSON)"
        hint={
          adapter && Object.keys(adapter.config_help).length
            ? Object.entries(adapter.config_help)
                .map(([k, h]) => `${k}: ${h}`)
                .join(" · ")
            : "Adapter settings."
        }
      >
        <Textarea value={v.config} onChange={(e) => set({ config: e.target.value })} rows={8} className="font-mono text-xs" dir="ltr" />
      </Field>
      <Field label="Notes">
        <Textarea value={v.notes} onChange={(e) => set({ notes: e.target.value })} rows={2} />
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={v.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> Enabled
      </label>
      {configError ? <p className="text-sm text-destructive">{configError}</p> : null}
      <ErrorText error={save.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          {source ? "Save" : "Add source"}
        </Button>
      </div>
    </form>
  );
}

// Source registry and health (TR-01, TR-14, RW-01, RW-07, AM-08).
export default function SourcesPage() {
  const [module, setModule] = useState<Module>("tender");
  const current = MODULES.find((m) => m.value === module) ?? MODULES[0]!;
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "settings", "W");
  const [editing, setEditing] = useState<Source | "new" | null>(null);
  const [started, setStarted] = useState<string | null>(null);

  const sources = useQuery({
    queryKey: ["sources", module],
    queryFn: () => api<Source[]>("/sources", { query: { module } }),
    refetchInterval: 15_000,
  });
  const adapters = useQuery({ queryKey: ["sources", "adapters"], queryFn: () => api<Adapter[]>("/sources/adapters") });
  const run = useMutation({
    mutationFn: (id: string) => api<JobRun>(`/sources/${id}/run`, { method: "POST" }),
    onSuccess: (_run, id) => {
      setStarted(id);
      qc.invalidateQueries({ queryKey: ["sources"] });
    },
  });
  const done = () => {
    qc.invalidateQueries({ queryKey: ["sources"] });
    setEditing(null);
  };

  return (
    <>
      <PageHeader
        title="Sources"
        description="Public sites the crawlers read. Runs and errors also appear in the job monitor."
        actions={
          canWrite ? (
            <Button onClick={() => setEditing("new")}>
              <Plus /> Add source
            </Button>
          ) : null
        }
      />
      <div role="tablist" aria-label="Source type" className="mb-4 flex flex-wrap gap-2">
        {MODULES.map((m) => (
          <Button key={m.value} role="tab" aria-selected={module === m.value} variant={module === m.value ? "secondary" : "ghost"} onClick={() => setModule(m.value)}>
            {m.label}
          </Button>
        ))}
      </div>
      <p className="mb-4 text-sm text-muted-foreground">{current.description}</p>
      <ErrorText error={sources.error ?? run.error} />
      {sources.isLoading ? <Loading /> : null}
      <div className="grid gap-4 md:grid-cols-2">
        {sources.data?.map((s) => {
          const h = HEALTH[s.health] ?? HEALTH.never;
          return (
            <Card key={s.id}>
              <CardHeader>
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <CardTitle className="flex items-center gap-2">
                      {s.name} <Badge variant={h.variant}>{h.label}</Badge>
                    </CardTitle>
                    <CardDescription className="mt-1 truncate">
                      <span className="font-mono">{s.adapter_key}</span> ·{" "}
                      <a href={s.base_url} target="_blank" rel="noopener noreferrer" className="hover:underline">
                        {s.base_url}
                      </a>
                    </CardDescription>
                  </div>
                  {canWrite ? (
                    <div className="flex shrink-0 gap-2">
                      <Button size="sm" variant="outline" onClick={() => setEditing(s)} aria-label={`Edit ${s.name}`}>
                        <Pencil />
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => run.mutate(s.id)} disabled={!s.enabled || run.isPending}>
                        <Play /> Run now
                      </Button>
                    </div>
                  ) : null}
                </div>
              </CardHeader>
              <CardContent>
                <dl className="grid grid-cols-[9rem_1fr] gap-y-1 text-sm">
                  <dt className="text-muted-foreground">Schedule</dt>
                  <dd className="font-mono text-xs">{s.schedule_cron}</dd>
                  <dt className="text-muted-foreground">Last run</dt>
                  <dd>
                    {formatDateTime(s.last_run_at)} {s.last_status ? <span className="text-muted-foreground">({s.last_status})</span> : null}
                  </dd>
                  <dt className="text-muted-foreground">Last success</dt>
                  <dd>{formatDateTime(s.last_success_at)}</dd>
                  <dt className="text-muted-foreground">Empty runs in a row</dt>
                  <dd>{s.consecutive_empty_runs}</dd>
                  {module !== "tender" ? (
                    <>
                      <dt className="text-muted-foreground">Sectors</dt>
                      <dd>
                        <SectorBadges slugs={s.sectors} />
                      </dd>
                      <dt className="text-muted-foreground">Account types</dt>
                      <dd className="text-xs">{s.account_type_slugs.join(", ") || "—"}</dd>
                    </>
                  ) : null}
                </dl>
                {s.last_error ? (
                  <p className="mt-3 rounded-md bg-destructive/10 p-2 text-xs text-destructive" dir="auto">
                    {s.last_error}
                  </p>
                ) : null}
                {s.notes ? <p className="mt-3 text-xs text-muted-foreground">{s.notes}</p> : null}
                {started === s.id ? (
                  <p className="mt-3 text-xs text-primary">
                    Crawl queued. Follow it in the <Link href="/admin/jobs" className="underline">job monitor</Link>.
                  </p>
                ) : null}
              </CardContent>
            </Card>
          );
        })}
      </div>
      <Dialog
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={editing === "new" ? `Add a source: ${current.label.toLowerCase()}` : "Edit source"}
        className="max-w-2xl"
      >
        {editing !== null ? (
          <SourceForm source={editing === "new" ? undefined : editing} module={editing === "new" ? module : (editing.module as Module)} adapters={adapters.data ?? []} onDone={done} />
        ) : null}
      </Dialog>
    </>
  );
}
