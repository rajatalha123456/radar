"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, Columns3, Plus, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { ExportButton } from "@/components/export-button";
import { SectorPicker, SectorSelect } from "@/components/sector-picker";
import { TenderTable } from "@/components/tender-table";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import {
  DEFAULT_FILTERS,
  deleteView,
  filtersToQuery,
  loadViews,
  pktLocalToIso,
  saveView,
  STAGES,
  type SavedView,
  type Tender,
  type TenderFilters,
  type TenderListItem,
} from "@/lib/tenders";

const SORTS = [
  { value: "-score", label: "Highest score" },
  { value: "closing_at", label: "Closing soonest" },
  { value: "-published_at", label: "Newest published" },
  { value: "-created_at", label: "Newest found" },
  { value: "agency_name", label: "Agency A-Z" },
];

function Filters({ value, onChange }: { value: TenderFilters; onChange: (f: TenderFilters) => void }) {
  const set = (patch: Partial<TenderFilters>) => onChange({ ...value, ...patch });
  const toggleStage = (stage: string) => {
    const current = value.stage ?? [];
    set({ stage: current.includes(stage) ? current.filter((s) => s !== stage) : [...current, stage] });
  };
  return (
    <div className="grid gap-3">
      <div className="grid gap-3 md:grid-cols-[2fr_1fr_1fr_1fr]">
        <Input
          value={value.q ?? ""}
          onChange={(e) => set({ q: e.target.value })}
          placeholder="Search title, agency or reference…"
          dir="auto"
          aria-label="Search tenders"
        />
        <SectorSelect value={value.sector ?? ""} onChange={(sector) => set({ sector })} aria-label="Sector" />
        <Select
          value={value.min_score === undefined ? "" : String(value.min_score)}
          onChange={(e) => set({ min_score: e.target.value === "" ? undefined : Number(e.target.value) })}
          aria-label="Minimum score"
        >
          <option value="">Any score</option>
          <option value="70">70+ (alert)</option>
          <option value="40">40+</option>
        </Select>
        <Select value={value.sort ?? "-score"} onChange={(e) => set({ sort: e.target.value })} aria-label="Sort">
          {SORTS.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </Select>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {STAGES.map((s) => (
          <Button
            key={s.value}
            size="sm"
            variant={value.stage?.includes(s.value) ? "default" : "outline"}
            onClick={() => toggleStage(s.value)}
          >
            {s.label}
          </Button>
        ))}
        <span className="mx-2 h-5 w-px bg-border" />
        {(
          [
            ["open_only", "Open only"],
            ["it_only", "IT only"],
            ["mine", "Mine"],
          ] as const
        ).map(([key, label]) => (
          <label key={key} className="flex items-center gap-1.5">
            <input type="checkbox" checked={!!value[key]} onChange={(e) => set({ [key]: e.target.checked })} />
            {label}
          </label>
        ))}
      </div>
    </div>
  );
}

function SavedViews({ filters, onApply }: { filters: TenderFilters; onApply: (f: TenderFilters) => void }) {
  const [views, setViews] = useState<SavedView[]>(() => loadViews());
  const [name, setName] = useState("");
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Bookmark className="size-4 text-muted-foreground" />
      {views.length === 0 ? <span className="text-xs text-muted-foreground">No saved views.</span> : null}
      {views.map((v) => (
        <span key={v.name} className="inline-flex items-center rounded-md border border-border">
          <button className="px-2 py-1 text-xs hover:bg-muted" onClick={() => onApply(v.filters)}>
            {v.name}
          </button>
          <button
            className="border-l border-border px-1.5 py-1 text-muted-foreground hover:bg-muted"
            aria-label={`Delete view ${v.name}`}
            onClick={() => setViews(deleteView(v.name))}
          >
            <Trash2 className="size-3" />
          </button>
        </span>
      ))}
      <form
        className="ml-auto flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) {
            setViews(saveView(name.trim(), filters));
            setName("");
          }
        }}
      >
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name this view" className="h-8 w-40" />
        <Button size="sm" variant="outline" type="submit" disabled={!name.trim()}>
          Save view
        </Button>
      </form>
    </div>
  );
}

function ManualAddForm({ onDone }: { onDone: (t: Tender) => void }) {
  const [v, setV] = useState({
    title: "",
    agency_name: "",
    url: "",
    reference_no: "",
    sectors: [] as string[],
    closing_at: "",
    description: "",
  });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const create = useMutation({
    mutationFn: () =>
      api<Tender>("/tenders", {
        method: "POST",
        body: {
          title: v.title,
          agency_name: v.agency_name || undefined,
          url: v.url || undefined,
          reference_no: v.reference_no || undefined,
          sectors: v.sectors.length ? v.sectors : undefined,
          closing_at: pktLocalToIso(v.closing_at),
          description: v.description || undefined,
        },
      }),
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <Field label="Title">
        <Input required minLength={3} value={v.title} onChange={(e) => set({ title: e.target.value })} dir="auto" />
      </Field>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Procuring agency">
          <Input value={v.agency_name} onChange={(e) => set({ agency_name: e.target.value })} dir="auto" />
        </Field>
        <Field label="Reference no.">
          <Input value={v.reference_no} onChange={(e) => set({ reference_no: e.target.value })} />
        </Field>
        <Field label="Closing (Pakistan time)">
          <Input type="datetime-local" value={v.closing_at} onChange={(e) => set({ closing_at: e.target.value })} />
        </Field>
      </div>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Sectors</span>
        <SectorPicker value={v.sectors} onChange={(sectors) => set({ sectors })} />
        <p className="text-xs text-muted-foreground">Leave empty to let keywords and the AI decide.</p>
      </div>
      <Field label="Link to the tender" hint="Optional. The public page or PDF.">
        <Input type="url" value={v.url} onChange={(e) => set({ url: e.target.value })} />
      </Field>
      <Field label="Description or pasted tender text" hint="The AI reads this to extract fields and score it.">
        <Textarea value={v.description} onChange={(e) => set({ description: e.target.value })} rows={6} />
      </Field>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          {create.isPending ? "Adding…" : "Add tender"}
        </Button>
      </div>
    </form>
  );
}

function UploadTenderForm({ onDone }: { onDone: (t: Tender) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [agency, setAgency] = useState("");
  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append("file", file as File);
      form.append("title", title);
      if (agency) form.append("agency_name", agency);
      return api<Tender>("/tenders/upload", { method: "POST", form });
    },
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (file) upload.mutate();
      }}
    >
      <Field label="Advert file" hint="PDF or image. Scanned adverts are read with OCR (first 20 pages).">
        <Input
          type="file"
          accept=".pdf,.png,.jpg,.jpeg,.docx"
          required
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </Field>
      <Field label="Title">
        <Input required minLength={3} value={title} onChange={(e) => setTitle(e.target.value)} dir="auto" />
      </Field>
      <Field label="Procuring agency">
        <Input value={agency} onChange={(e) => setAgency(e.target.value)} dir="auto" />
      </Field>
      <ErrorText error={upload.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={!file || upload.isPending}>
          {upload.isPending ? "Uploading…" : "Upload"}
        </Button>
      </div>
    </form>
  );
}

function Tenders() {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "tenders", "W");
  const [filters, setFilters] = useState<TenderFilters>(() =>
    params.get("mine") ? { ...DEFAULT_FILTERS, mine: true } : DEFAULT_FILTERS,
  );
  const [page, setPage] = useState(1);
  const [dialog, setDialog] = useState<"add" | "upload" | null>(null);

  const tenders = useQuery({
    queryKey: ["tenders", "list", filters, page],
    queryFn: () => api<Page<TenderListItem>>("/tenders", { query: filtersToQuery(filters, page) }),
    placeholderData: (prev) => prev,
  });
  const applyFilters = (f: TenderFilters) => {
    setFilters(f);
    setPage(1);
  };
  const opened = (t: Tender) => {
    qc.invalidateQueries({ queryKey: ["tenders"] });
    setDialog(null);
    router.push(`/tenders/${t.id}`);
  };
  const totalPages = tenders.data ? Math.max(1, Math.ceil(tenders.data.total / tenders.data.page_size)) : 1;

  return (
    <>
      <PageHeader
        title="Tenders"
        description="Public tenders found by the crawlers, scored against the knowledge base. Times are Pakistan time."
        actions={
          <>
            <ExportButton entity="tenders" query={{ q: filters.q, status: filters.stage }} />
            <Button variant="outline" asChild>
              <Link href="/tenders/board">
                <Columns3 /> Board
              </Link>
            </Button>
            {canWrite ? (
              <>
                <Button variant="outline" onClick={() => setDialog("upload")}>
                  <Upload /> Upload advert
                </Button>
                <Button onClick={() => setDialog("add")}>
                  <Plus /> Add tender
                </Button>
              </>
            ) : null}
          </>
        }
      />
      <Card className="mb-4">
        <CardContent className="grid gap-4 pt-5">
          <Filters value={filters} onChange={applyFilters} />
          <SavedViews filters={filters} onApply={applyFilters} />
        </CardContent>
      </Card>
      <Card>
        <CardContent className="pt-5">
          {tenders.isLoading ? <Loading /> : <TenderTable items={tenders.data?.items ?? []} />}
          <ErrorText error={tenders.error} />
          {tenders.data && tenders.data.total > 0 ? (
            <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
              <span>
                {tenders.data.total} tender{tenders.data.total === 1 ? "" : "s"}
              </span>
              <span className="flex items-center gap-2">
                <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  Previous
                </Button>
                Page {page} of {totalPages}
                <Button size="sm" variant="outline" disabled={page >= totalPages} onClick={() => setPage(page + 1)}>
                  Next
                </Button>
              </span>
            </div>
          ) : null}
        </CardContent>
      </Card>
      <Dialog open={dialog === "add"} onClose={() => setDialog(null)} title="Add a tender by hand" className="max-w-2xl">
        <ManualAddForm onDone={opened} />
      </Dialog>
      <Dialog open={dialog === "upload"} onClose={() => setDialog(null)} title="Upload a tender advert">
        <UploadTenderForm onDone={opened} />
      </Dialog>
    </>
  );
}

export default function TendersPage() {
  return (
    <Suspense>
      <Tenders />
    </Suspense>
  );
}
