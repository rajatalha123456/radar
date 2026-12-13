"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus, Search, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import { DataTable } from "@/components/data-table";
import { SectorBadges } from "@/components/sector-picker";
import { KBForm, type KBFormValues } from "@/components/kb-form";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/input";
import { api, type KBItem, type Page, type SearchHit } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { cn, daysUntil, formatDate, formatDateTime, KB_TYPES, kbTypeLabel } from "@/lib/utils";

const columns: ColumnDef<KBItem, unknown>[] = [
  {
    accessorKey: "title",
    header: "Title",
    cell: ({ row }) => (
      <Link href={`/kb/${row.original.id}`} className="font-medium hover:underline" dir="auto">
        {row.original.title}
      </Link>
    ),
  },
  { accessorKey: "type", header: "Type", cell: ({ getValue }) => kbTypeLabel(String(getValue())) },
  {
    id: "sectors",
    accessorFn: (r) => r.sectors.join(", "),
    header: "Sectors",
    cell: ({ row }) => <SectorBadges slugs={row.original.sectors} />,
  },
  {
    accessorKey: "expiry_date",
    header: "Expiry",
    cell: ({ row }) => {
      const d = row.original.expiry_date;
      if (!d) return "—";
      const days = daysUntil(d);
      return (
        <span className={cn(days <= 30 && "font-medium text-warning", days < 0 && "text-destructive")}>
          {formatDate(d)}
        </span>
      );
    },
  },
  {
    accessorKey: "embedding_status",
    header: "Search index",
    cell: ({ getValue }) => <StatusBadge status={String(getValue())} />,
  },
  { accessorKey: "updated_at", header: "Updated", cell: ({ getValue }) => formatDateTime(String(getValue())) },
];

function SemanticSearch({ autoFocus }: { autoFocus: boolean }) {
  const [q, setQ] = useState("");
  const [submitted, setSubmitted] = useState("");
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (autoFocus) ref.current?.focus();
  }, [autoFocus]);
  const search = useQuery({
    queryKey: ["kb", "search", submitted],
    queryFn: () =>
      api<{ mode: string; note: string | null; hits: SearchHit[] }>("/kb/search", { query: { q: submitted } }),
    enabled: submitted.length >= 2,
  });
  return (
    <Card className="mb-6">
      <CardContent className="grid gap-3 pt-5">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setSubmitted(q.trim());
          }}
        >
          <Input
            ref={ref}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Semantic search, e.g. “goAML reporting for a microfinance bank”"
            dir="auto"
          />
          <Button type="submit" variant="secondary">
            <Search /> Search
          </Button>
        </form>
        {search.isFetching ? <Loading label="Searching…" /> : null}
        <ErrorText error={search.error} />
        {search.data ? (
          <div className="grid gap-2">
            {search.data.note ? <p className="text-xs text-warning">{search.data.note}</p> : null}
            {search.data.hits.length === 0 ? <Empty>No matches.</Empty> : null}
            {search.data.hits.map((hit) => (
              <Link
                key={hit.chunk_id}
                href={`/kb/${hit.item_id}`}
                className="rounded-md border border-border p-3 hover:bg-muted/50"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium" dir="auto">
                    {hit.title}
                  </span>
                  <span className="flex gap-2">
                    <Badge variant="secondary">{kbTypeLabel(hit.type)}</Badge>
                    {search.data.mode === "semantic" ? (
                      <Badge variant="outline">{Math.round(hit.score * 100)}% match</Badge>
                    ) : null}
                  </span>
                </div>
                <p className="mt-1 line-clamp-2 text-sm text-muted-foreground" dir="auto">
                  {hit.text}
                </p>
              </Link>
            ))}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function UploadForm({ onDone }: { onDone: (item: KBItem) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [type, setType] = useState("company_doc");
  const [title, setTitle] = useState("");
  const [expiry, setExpiry] = useState("");
  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append("file", file as File);
      form.append("type", type);
      const meta: Record<string, string> = {};
      if (title) meta.title = title;
      if (expiry) meta.expiry_date = expiry;
      form.append("metadata", JSON.stringify(meta));
      return api<KBItem>("/kb/items/upload", { method: "POST", form });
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
      <Field label="File" hint="PDF or DOCX. Text is extracted automatically (scanned PDFs use OCR).">
        <Input type="file" accept=".pdf,.docx" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </Field>
      <Field label="Type">
        <Select value={type} onChange={(e) => setType(e.target.value)}>
          {KB_TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Title" hint="Defaults to the file name.">
        <Input value={title} onChange={(e) => setTitle(e.target.value)} />
      </Field>
      {type === "company_doc" ? (
        <Field label="Expiry date">
          <Input type="date" value={expiry} onChange={(e) => setExpiry(e.target.value)} />
        </Field>
      ) : null}
      <ErrorText error={upload.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={!file || upload.isPending}>
          {upload.isPending ? "Uploading…" : "Upload"}
        </Button>
      </div>
    </form>
  );
}

function KnowledgeBase() {
  const params = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [type, setType] = useState("");
  const [dialog, setDialog] = useState<"create" | "upload" | null>(null);
  const canWrite = can(me, "knowledge_base", "W");

  const items = useQuery({
    queryKey: ["kb", "items", type],
    queryFn: () => api<Page<KBItem>>("/kb/items", { query: { type, page_size: 100 } }),
  });

  const create = useMutation({
    mutationFn: (values: KBFormValues) => api<KBItem>("/kb/items", { method: "POST", body: values }),
    onSuccess: (item) => {
      qc.invalidateQueries({ queryKey: ["kb"] });
      setDialog(null);
      router.push(`/kb/${item.id}`);
    },
  });

  return (
    <>
      <PageHeader
        title="Knowledge base"
        description="What NovuLabs can do. All AI matching and drafting reads from here."
        actions={
          <>
            <Button variant="ghost" asChild>
              <Link href="/kb/coverage">Coverage by sector</Link>
            </Button>
            {canWrite ? (
              <>
                <Button variant="outline" onClick={() => setDialog("upload")}>
                  <Upload /> Upload PDF/DOCX
                </Button>
                <Button onClick={() => setDialog("create")}>
                  <Plus /> New item
                </Button>
              </>
            ) : null}
          </>
        }
      />
      <SemanticSearch autoFocus={params.get("focus") === "search"} />
      <div className="mb-4 flex flex-wrap gap-2">
        {[{ value: "", label: "All" }, ...KB_TYPES].map((t) => (
          <Button key={t.value} size="sm" variant={type === t.value ? "default" : "outline"} onClick={() => setType(t.value)}>
            {t.label}
          </Button>
        ))}
      </div>
      <Card>
        <CardContent className="pt-5">
          {items.isLoading ? (
            <Loading />
          ) : (
            <DataTable data={items.data?.items ?? []} columns={columns} filterPlaceholder="Filter this list…" />
          )}
          <ErrorText error={items.error} />
          {items.data && items.data.total > items.data.items.length ? (
            <p className="mt-2 text-xs text-muted-foreground">
              Showing {items.data.items.length} of {items.data.total}. Use search to find others.
            </p>
          ) : null}
        </CardContent>
      </Card>
      <Dialog open={dialog === "create"} onClose={() => setDialog(null)} title="New knowledge-base item" className="max-w-2xl">
        <KBForm submitLabel="Create" pending={create.isPending} error={create.error} onSubmit={(v) => create.mutate(v)} />
      </Dialog>
      <Dialog open={dialog === "upload"} onClose={() => setDialog(null)} title="Upload a document">
        <UploadForm
          onDone={(item) => {
            qc.invalidateQueries({ queryKey: ["kb"] });
            setDialog(null);
            router.push(`/kb/${item.id}`);
          }}
        />
      </Dialog>
    </>
  );
}

export default function KnowledgeBasePage() {
  return (
    <Suspense>
      <KnowledgeBase />
    </Suspense>
  );
}
