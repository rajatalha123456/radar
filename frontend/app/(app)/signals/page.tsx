"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { ExportButton } from "@/components/export-button";
import { SectorBadges, SectorPicker, SectorSelect } from "@/components/sector-picker";
import { AIStatusBadge, ScoreBadge } from "@/components/tender-badges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { AIProblemNote, Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import {
  type ProductOption,
  type Signal,
  type SignalDetail,
  SIGNAL_STATUSES,
  SIGNAL_TYPES,
  signalTypeLabel,
} from "@/lib/signals";
import { formatDate } from "@/lib/utils";

const PAGE_SIZE = 30;

function ManualSignal({ onDone }: { onDone: (id: string) => void }) {
  const [v, setV] = useState({ title: "", company_name: "", city: "", url: "", details: "", sectors: [] as string[] });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const create = useMutation({
    mutationFn: () =>
      api<SignalDetail>("/signals", {
        method: "POST",
        body: { ...v, company_name: v.company_name || null, city: v.city || null, url: v.url || null },
      }),
    onSuccess: (signal) => onDone(signal.id),
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <Field label="What did you hear or see?">
        <Input required minLength={3} value={v.title} onChange={(e) => set({ title: e.target.value })} dir="auto" />
      </Field>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Company">
          <Input value={v.company_name} onChange={(e) => set({ company_name: e.target.value })} dir="auto" />
        </Field>
        <Field label="City">
          <Input value={v.city} onChange={(e) => set({ city: e.target.value })} />
        </Field>
      </div>
      <Field label="Link">
        <Input type="url" value={v.url} onChange={(e) => set({ url: e.target.value })} />
      </Field>
      <Field label="Details" hint="The AI scores it the same way as a signal from a source.">
        <Textarea rows={5} value={v.details} onChange={(e) => set({ details: e.target.value })} />
      </Field>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Sectors</span>
        <SectorPicker value={v.sectors} onChange={(sectors) => set({ sectors })} />
      </div>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Add signal
        </Button>
      </div>
    </form>
  );
}

function SignalActions({ signal, onChange }: { signal: SignalDetail; onChange: () => void }) {
  const { data: me } = useMe();
  const canWrite = can(me, "accounts", "W");
  const canLane = can(me, "product_lane", "W");
  const [product, setProduct] = useState("");
  const [reason, setReason] = useState("");
  const [company, setCompany] = useState(signal.company_name ?? "");
  const products = useQuery({ queryKey: ["signals", "products"], queryFn: () => api<ProductOption[]>("/signals/products") });
  const act = useMutation({
    mutationFn: ({ path, body, method = "POST" }: { path: string; body?: unknown; method?: "POST" | "PATCH" }) =>
      api<SignalDetail>(`/signals/${signal.id}/${path}`, { method, body }),
    onSuccess: onChange,
  });
  if (signal.status === "dismissed") {
    return canWrite ? (
      <div className="grid gap-2">
        <p className="text-sm">Dismissed: {signal.dismiss_reason}</p>
        <ErrorText error={act.error} />
        <div>
          <Button variant="outline" onClick={() => act.mutate({ path: "reopen" })}>
            Reopen
          </Button>
        </div>
      </div>
    ) : null;
  }
  if (signal.status === "actioned") {
    return (
      <p className="text-sm">
        Actioned {formatDate(signal.actioned_at)}.{" "}
        {signal.opportunity_id ? (
          <Link href="/pipeline" className="text-primary underline">
            See the pipeline
          </Link>
        ) : (
          "Added to a Product Lane list."
        )}
      </p>
    );
  }
  return (
    <div className="grid gap-4">
      {!signal.account_id && canWrite ? (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            act.mutate({ path: "account", method: "PATCH", body: { company_name: company } });
          }}
        >
          <div className="grow">
            <Field label="Company to link">
              <Input required value={company} onChange={(e) => setCompany(e.target.value)} />
            </Field>
          </div>
          <Button type="submit" variant="outline">
            Link account
          </Button>
        </form>
      ) : null}
      {canWrite ? (
        <div>
          <Button onClick={() => act.mutate({ path: "opportunity", body: {} })} disabled={!signal.account_id || act.isPending}>
            Create opportunity
          </Button>
        </div>
      ) : null}
      {canLane ? (
        <div className="flex flex-wrap items-end gap-2">
          <div className="grow">
            <Field label="Product" hint={products.data?.length === 0 ? "Add a product to the knowledge base first." : undefined}>
              <Select value={product} onChange={(e) => setProduct(e.target.value)}>
                <option value="">Choose a product</option>
                {products.data?.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Button
            variant="outline"
            disabled={!product || !signal.account_id || act.isPending}
            onClick={() => act.mutate({ path: "product-lead", body: { product_kb_id: product } })}
          >
            Add to Product Lane list
          </Button>
        </div>
      ) : null}
      {canWrite ? (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            act.mutate({ path: "dismiss", body: { reason } });
          }}
        >
          <div className="grow">
            <Field label="Reason for dismissing">
              <Input required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
          </div>
          <Button type="submit" variant="outline" disabled={act.isPending}>
            Dismiss
          </Button>
        </form>
      ) : null}
      <ErrorText error={act.error} />
    </div>
  );
}

function SignalPanel({ id }: { id: string }) {
  const qc = useQueryClient();
  const signal = useQuery({
    queryKey: ["signals", "one", id],
    queryFn: () => api<SignalDetail>(`/signals/${id}`),
    refetchInterval: (q) => (["pending", "waiting_quota"].includes(q.state.data?.ai_status ?? "") ? 3000 : false),
  });
  if (signal.isLoading) return <Loading />;
  const s = signal.data;
  if (!s) return <ErrorText error={signal.error} />;
  return (
    <div className="grid gap-4" data-testid="signal-detail">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="outline">{signalTypeLabel(s.signal_type)}</Badge>
        <span>{s.source_name ?? "Added by hand"}</span>
        <span>{formatDate(s.published_at ?? s.created_at)}</span>
        <AIStatusBadge status={s.ai_status} />
        <ScoreBadge score={s.opportunity_score} />
      </div>
      <p className="font-semibold" dir="auto">
        {s.title}
      </p>
      {s.url ? (
        <a href={s.url} target="_blank" rel="noopener noreferrer" className="truncate text-sm text-primary underline">
          {s.url}
        </a>
      ) : null}
      <dl className="grid grid-cols-[8rem_1fr] gap-y-1 text-sm">
        <dt className="text-muted-foreground">Account</dt>
        <dd>
          {s.account_id ? (
            <Link href={`/accounts/${s.account_id}`} className="text-primary underline">
              {s.account_name}
            </Link>
          ) : (
            "Not linked"
          )}
        </dd>
        <dt className="text-muted-foreground">City</dt>
        <dd>{s.city ?? "—"}</dd>
        <dt className="text-muted-foreground">Sectors</dt>
        <dd>
          <SectorBadges slugs={s.sectors} />
        </dd>
        <dt className="text-muted-foreground">Likely need</dt>
        <dd>{s.likely_need ?? "—"}</dd>
        <dt className="text-muted-foreground">Why this score</dt>
        <dd dir="auto">{s.reason ?? "—"}</dd>
        <dt className="text-muted-foreground">Opening line</dt>
        <dd dir="auto">{s.opening_line ?? "—"}</dd>
      </dl>
      <AIProblemNote status={s.ai_status} error={s.ai_error} className="text-sm text-destructive" />
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground">Source text</summary>
        <p className="mt-2 whitespace-pre-wrap" dir="auto">
          {s.raw_text}
        </p>
      </details>
      <SignalActions key={s.account_id ?? "unlinked"} signal={s} onChange={() => qc.invalidateQueries({ queryKey: ["signals"] })} />
    </div>
  );
}

// Signals inbox (SG-06): private-sector signals, filtered and acted on.
function SignalsInbox() {
  const router = useRouter();
  const open = useSearchParams().get("id");
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [f, setF] = useState({ q: "", sector: "", type: "", min_score: "", city: "", date_from: "", date_to: "", status: "new", sort: "-published_at" });
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(false);
  const signals = useQuery({
    queryKey: ["signals", "list", f, page],
    queryFn: () => api<Page<Signal>>("/signals", { query: { ...f, page, page_size: PAGE_SIZE } }),
    placeholderData: (prev) => prev,
    refetchInterval: 30_000,
  });
  const set = (patch: Partial<typeof f>) => {
    setF({ ...f, ...patch });
    setPage(1);
  };
  const total = signals.data?.total ?? 0;
  return (
    <>
      <PageHeader
        title="Signals"
        description="Private-sector leads from news, job posts, directories, website checks and the team."
        actions={
          <>
            <ExportButton entity="signals" query={{ q: f.q, status: f.status }} />
            {can(me, "accounts", "W") ? (
            <Button onClick={() => setAdding(true)}>
              <Plus /> Add signal
            </Button>
          ) : null}
          </>
        }
      />
      <Card className="mb-4">
        <CardContent className="grid gap-3 pt-5 md:grid-cols-4">
          <Input value={f.q} onChange={(e) => set({ q: e.target.value })} placeholder="Search signals…" aria-label="Search signals" dir="auto" className="md:col-span-2" />
          <SectorSelect value={f.sector} onChange={(sector) => set({ sector })} aria-label="Sector" />
          <Select value={f.type} onChange={(e) => set({ type: e.target.value })} aria-label="Signal type">
            <option value="">All types</option>
            {SIGNAL_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </Select>
          <Select value={f.min_score} onChange={(e) => set({ min_score: e.target.value })} aria-label="Minimum score">
            <option value="">Any score</option>
            <option value="40">40 or more</option>
            <option value="70">70 or more</option>
            <option value="85">85 or more</option>
          </Select>
          <Input value={f.city} onChange={(e) => set({ city: e.target.value })} placeholder="City" aria-label="City" />
          <Input type="date" value={f.date_from} onChange={(e) => set({ date_from: e.target.value })} aria-label="From date" />
          <Input type="date" value={f.date_to} onChange={(e) => set({ date_to: e.target.value })} aria-label="To date" />
          <Select value={f.status} onChange={(e) => set({ status: e.target.value })} aria-label="Status">
            {SIGNAL_STATUSES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </Select>
          <Select value={f.sort} onChange={(e) => set({ sort: e.target.value })} aria-label="Sort">
            <option value="-published_at">Newest first</option>
            <option value="-score">Highest score first</option>
          </Select>
        </CardContent>
      </Card>
      <ErrorText error={signals.error} />
      {signals.isLoading ? (
        <Loading />
      ) : signals.data?.items.length ? (
        <ul className="grid gap-3">
          {signals.data.items.map((s) => (
            <li key={s.id} data-testid="signal-item">
              <Card>
                <CardContent className="grid gap-2 pt-5">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <Badge variant="outline">{signalTypeLabel(s.signal_type)}</Badge>
                    <span>{s.source_name ?? "Added by hand"}</span>
                    <span>{formatDate(s.published_at ?? s.created_at)}</span>
                    {s.city ? <span>{s.city}</span> : null}
                    <AIStatusBadge status={s.ai_status} />
                    {s.status !== "new" ? <Badge variant="secondary">{s.status}</Badge> : null}
                  </div>
                  <div className="flex items-start justify-between gap-3">
                    <button type="button" className="text-left font-semibold hover:underline" onClick={() => router.push(`/signals?id=${s.id}`)} dir="auto">
                      {s.title}
                    </button>
                    <ScoreBadge score={s.opportunity_score} />
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    {s.account_name ? <Badge variant="secondary">{s.account_name}</Badge> : null}
                    {s.likely_need ? <span>Likely need: {s.likely_need}</span> : null}
                    <SectorBadges slugs={s.sectors} />
                  </div>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>No signals match these filters.</Empty>
      )}
      {total > PAGE_SIZE ? (
        <div className="mt-4 flex items-center justify-between text-sm">
          <span>
            Page {page} of {Math.ceil(total / PAGE_SIZE)} · {total} signals
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>
              Previous
            </Button>
            <Button size="sm" variant="outline" disabled={page * PAGE_SIZE >= total} onClick={() => setPage(page + 1)}>
              Next
            </Button>
          </div>
        </div>
      ) : null}
      <Dialog open={adding} onClose={() => setAdding(false)} title="Add a signal" className="max-w-2xl">
        {adding ? (
          <ManualSignal
            onDone={(id) => {
              setAdding(false);
              qc.invalidateQueries({ queryKey: ["signals"] });
              router.push(`/signals?id=${id}`);
            }}
          />
        ) : null}
      </Dialog>
      <Dialog open={!!open} onClose={() => router.push("/signals")} title="Signal" className="max-w-2xl">
        {open ? <SignalPanel key={open} id={open} /> : null}
      </Dialog>
    </>
  );
}

export default function SignalsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <SignalsInbox />
    </Suspense>
  );
}
