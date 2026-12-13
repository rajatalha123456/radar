"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { CalendarDays, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ExportButton } from "@/components/export-button";
import { AccountTypeSelect, SectorBadges, SectorPicker, SectorSelect } from "@/components/sector-picker";
import { AIStatusBadge, ScoreBadge } from "@/components/tender-badges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { REG_STATUSES, type RegulatoryItem, type RegulatoryListItem } from "@/lib/regulatory";
import { useAccountTypes } from "@/lib/sectors";
import { humanize } from "@/lib/tenders";
import { formatDate } from "@/lib/utils";

const PAGE_SIZE = 30;

function ManualItem({ onDone }: { onDone: (id: string) => void }) {
  const [v, setV] = useState({ regulator: "", title: "", ref_no: "", url: "", published_at: "", text: "", sectors: [] as string[] });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const create = useMutation({
    mutationFn: () =>
      api<RegulatoryItem>("/regulatory", {
        method: "POST",
        body: {
          ...v,
          ref_no: v.ref_no || null,
          url: v.url || null,
          published_at: v.published_at ? `${v.published_at}T00:00:00+05:00` : null,
        },
      }),
    onSuccess: (item) => onDone(item.id),
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <div className="grid gap-4 md:grid-cols-3">
        <Field label="Regulator">
          <Input required minLength={2} value={v.regulator} onChange={(e) => set({ regulator: e.target.value })} placeholder="SBP" />
        </Field>
        <Field label="Reference no.">
          <Input value={v.ref_no} onChange={(e) => set({ ref_no: e.target.value })} />
        </Field>
        <Field label="Published">
          <Input type="date" value={v.published_at} onChange={(e) => set({ published_at: e.target.value })} />
        </Field>
      </div>
      <Field label="Title">
        <Input required minLength={3} value={v.title} onChange={(e) => set({ title: e.target.value })} dir="auto" />
      </Field>
      <Field label="Link">
        <Input type="url" value={v.url} onChange={(e) => set({ url: e.target.value })} />
      </Field>
      <Field label="Text of the notice" hint="Paste the circular. The AI summarises it and links affected accounts.">
        <Textarea rows={8} value={v.text} onChange={(e) => set({ text: e.target.value })} dir="auto" />
      </Field>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Sectors</span>
        <SectorPicker value={v.sectors} onChange={(sectors) => set({ sectors })} />
      </div>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Add notice
        </Button>
      </div>
    </form>
  );
}

// Regulatory feed (RW-01..RW-05, RW-07): notices from regulators, scored for opportunity.
export default function RegulatoryPage() {
  const router = useRouter();
  const { data: me } = useMe();
  const canWrite = can(me, "regulatory", "W");
  const types = useAccountTypes();
  const [f, setF] = useState({ q: "", regulator: "", sector: "", status: "", account_type: "", min_score: "", sort: "-published_at" });
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(false);
  const regulators = useQuery({ queryKey: ["regulatory", "regulators"], queryFn: () => api<string[]>("/regulatory/regulators") });
  const items = useQuery({
    queryKey: ["regulatory", f, page],
    queryFn: () => api<Page<RegulatoryListItem>>("/regulatory", { query: { ...f, page, page_size: PAGE_SIZE } }),
    placeholderData: (prev) => prev,
  });
  const set = (patch: Partial<typeof f>) => {
    setF({ ...f, ...patch });
    setPage(1);
  };
  const typeName = (slug: string) => types.data?.find((t) => t.slug === slug)?.name ?? humanize(slug);
  const total = items.data?.total ?? 0;
  return (
    <>
      <PageHeader
        title="Regulatory watch"
        description="Circulars and notices from regulators, summarised and linked to the accounts they affect."
        actions={
          <div className="flex gap-2">
            <ExportButton entity="regulatory" query={{ q: f.q, status: f.status }} />
            <Button variant="outline" asChild>
              <Link href="/regulatory/calendar">
                <CalendarDays /> Compliance calendar
              </Link>
            </Button>
            {canWrite ? (
              <Button onClick={() => setAdding(true)}>
                <Plus /> Add notice
              </Button>
            ) : null}
          </div>
        }
      />
      <Card className="mb-4">
        <CardContent className="grid gap-3 pt-5 md:grid-cols-4">
          <Input value={f.q} onChange={(e) => set({ q: e.target.value })} placeholder="Search notices…" aria-label="Search notices" dir="auto" className="md:col-span-2" />
          <Select value={f.regulator} onChange={(e) => set({ regulator: e.target.value })} aria-label="Regulator">
            <option value="">All regulators</option>
            {regulators.data?.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </Select>
          <SectorSelect value={f.sector} onChange={(sector) => set({ sector })} aria-label="Sector" />
          <AccountTypeSelect value={f.account_type} onChange={(account_type) => set({ account_type })} allowAll aria-label="Affected account type" />
          <Select value={f.status} onChange={(e) => set({ status: e.target.value })} aria-label="Status">
            <option value="">Any status</option>
            {REG_STATUSES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </Select>
          <Select value={f.min_score} onChange={(e) => set({ min_score: e.target.value })} aria-label="Minimum score">
            <option value="">Any score</option>
            <option value="40">40 or more</option>
            <option value="60">60 or more</option>
            <option value="80">80 or more</option>
          </Select>
          <Select value={f.sort} onChange={(e) => set({ sort: e.target.value })} aria-label="Sort">
            <option value="-published_at">Newest first</option>
            <option value="-score">Highest score first</option>
          </Select>
        </CardContent>
      </Card>
      <ErrorText error={items.error} />
      {items.isLoading ? (
        <Loading />
      ) : items.data?.items.length ? (
        <ul className="grid gap-3">
          {items.data.items.map((r) => (
            <li key={r.id} data-testid="regulatory-item">
              <Card>
                <CardContent className="grid gap-2 pt-5">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <Badge variant="secondary">{r.regulator}</Badge>
                    {r.ref_no ? <span>{r.ref_no}</span> : null}
                    <span>{formatDate(r.published_at ?? r.created_at)}</span>
                    <AIStatusBadge status={r.ai_status} />
                    {r.status !== "new" ? <Badge variant="outline">{humanize(r.status)}</Badge> : null}
                  </div>
                  <div className="flex items-start justify-between gap-3">
                    <Link href={`/regulatory/${r.id}`} className="font-semibold hover:underline" dir="auto">
                      {r.title}
                    </Link>
                    <ScoreBadge score={r.opportunity_score} />
                  </div>
                  {r.summary ? (
                    <p className="line-clamp-3 text-sm" dir="auto">
                      {r.summary}
                    </p>
                  ) : null}
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <SectorBadges slugs={r.sectors} />
                    {r.affected_entity_types.map((t) => (
                      <Badge key={t} variant="outline">
                        {typeName(t)}
                      </Badge>
                    ))}
                    {r.deadlines.length ? (
                      <span className="text-muted-foreground">
                        Next deadline {formatDate([...r.deadlines].sort((a, b) => a.date.localeCompare(b.date))[0]?.date)}
                      </span>
                    ) : null}
                  </div>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>No notices match these filters.</Empty>
      )}
      {total > PAGE_SIZE ? (
        <div className="mt-4 flex items-center justify-between text-sm">
          <span>
            Page {page} of {Math.ceil(total / PAGE_SIZE)} · {total} notices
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
      <Dialog open={adding} onClose={() => setAdding(false)} title="Add a regulatory notice" className="max-w-2xl">
        {adding ? <ManualItem onDone={(id) => router.push(`/regulatory/${id}`)} /> : null}
      </Dialog>
    </>
  );
}
