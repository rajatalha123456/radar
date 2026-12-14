"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Plus, Sparkles } from "lucide-react";
import { useState } from "react";

import { ExportButton } from "@/components/export-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { AIProblemNote, Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { calendarWeeks, CONTENT_STATUSES, CONTENT_TYPES, type ContentItem, contentActions, contentTypeLabel } from "@/lib/outreach";
import { can } from "@/lib/permissions";
import { cn, formatDate, formatDateTime } from "@/lib/utils";

type SourceOption = { id: string; title: string; kind: string; detail: string | null };

const STATUS_VARIANT = { idea: "secondary", draft: "ai", approved: "success", published: "default" } as const;

function NewItem({ onDone }: { onDone: (item: ContentItem) => void }) {
  const [form, setForm] = useState({ type: "linkedin", source_type: "regulatory", source_id: "", title: "", brief: "", planned_for: "", generate: true });
  const [q, setQ] = useState("");
  const sources = useQuery({
    queryKey: ["content-sources", form.source_type, q],
    queryFn: () => api<SourceOption[]>("/content/sources", { query: { kind: form.source_type, q } }),
    enabled: form.source_type !== "manual",
  });
  const create = useMutation({
    mutationFn: () =>
      api<ContentItem>("/content", {
        body: {
          ...form,
          source_id: form.source_type === "manual" ? null : form.source_id || null,
          title: form.title || null,
          planned_for: form.planned_for || null,
          brief: form.brief || null,
        },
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
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Type">
          <Select value={form.type} onChange={(e) => set({ type: e.target.value })}>
            {CONTENT_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Based on">
          <Select value={form.source_type} onChange={(e) => set({ source_type: e.target.value, source_id: "" })}>
            <option value="regulatory">A regulatory item</option>
            <option value="case_study">A case study (anonymised)</option>
            <option value="product">A product update</option>
            <option value="manual">My own angle</option>
          </Select>
        </Field>
      </div>
      {form.source_type !== "manual" ? (
        <div className="grid gap-2">
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search sources…" aria-label="Search sources" />
          <Select value={form.source_id} onChange={(e) => set({ source_id: e.target.value })} aria-label="Source" required>
            <option value="">Choose…</option>
            {sources.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.detail ? `${s.detail}: ` : ""}
                {s.title}
              </option>
            ))}
          </Select>
          {form.source_type === "case_study" ? (
            <p className="text-xs text-muted-foreground">Case studies under NDA are not listed. The client&apos;s name is removed before the text goes to the AI.</p>
          ) : null}
        </div>
      ) : null}
      <Field label="Title" hint={form.source_type === "manual" ? "Required" : "Optional: the source title is used"}>
        <Input value={form.title} onChange={(e) => set({ title: e.target.value })} dir="auto" />
      </Field>
      <Field label="Angle" hint="What should the piece say? Who is it for?">
        <Textarea rows={3} value={form.brief} onChange={(e) => set({ brief: e.target.value })} dir="auto" />
      </Field>
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Planned for">
          <Input type="date" value={form.planned_for} onChange={(e) => set({ planned_for: e.target.value })} />
        </Field>
        <label className="flex items-end gap-2 pb-2 text-sm">
          <input type="checkbox" checked={form.generate} onChange={(e) => set({ generate: e.target.checked })} /> Write a draft with AI now
        </label>
      </div>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Save
        </Button>
      </div>
    </form>
  );
}

function ItemEditor({ item, canWrite, canApprove, onChanged }: { item: ContentItem; canWrite: boolean; canApprove: boolean; onChanged: () => void }) {
  const [body, setBody] = useState(item.body);
  const [url, setUrl] = useState("");
  const [copied, setCopied] = useState(false);
  const actions = contentActions(item, canWrite, canApprove);
  const save = useMutation({ mutationFn: () => api<ContentItem>(`/content/${item.id}`, { method: "PATCH", body: { body } }), onSuccess: onChanged });
  const act = useMutation({
    mutationFn: ({ what, body: payload }: { what: string; body?: unknown }) => api<ContentItem>(`/content/${item.id}/${what}`, { method: "POST", body: payload }),
    onSuccess: onChanged,
  });
  return (
    <div className="grid gap-3" data-testid="content-editor">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant={STATUS_VARIANT[item.status]}>{item.status}</Badge>
        <span className="text-muted-foreground">
          {contentTypeLabel(item.type)} · from {item.source_type.replace("_", " ")}
          {item.planned_for ? ` · planned ${formatDate(item.planned_for)}` : ""}
          {item.approved_by_name ? ` · approved by ${item.approved_by_name}` : ""}
        </span>
        {item.ai_status === "pending" ? <Badge variant="ai">AI is writing…</Badge> : null}
      </div>
      {item.brief ? <p className="text-sm text-muted-foreground" dir="auto">Angle: {item.brief}</p> : null}
      <AIProblemNote status={item.ai_status} error={item.ai_error} className="text-sm text-warning" />
      <Textarea
        rows={12}
        value={body}
        onChange={(e) => setBody(e.target.value)}
        readOnly={!canWrite || item.status === "published"}
        dir="auto"
        aria-label="Text"
      />
      {item.status === "approved" && body !== item.body ? <p className="text-xs text-warning">Saving changes sends the text back to draft for approval.</p> : null}
      <ErrorText error={save.error ?? act.error} />
      <div className="flex flex-wrap gap-2">
        {canWrite && item.status !== "published" ? (
          <Button size="sm" variant="outline" onClick={() => save.mutate()} disabled={save.isPending || body === item.body}>
            Save text
          </Button>
        ) : null}
        {actions.generate ? (
          <Button size="sm" variant="outline" onClick={() => act.mutate({ what: "generate" })} disabled={act.isPending}>
            <Sparkles /> {item.body ? "Write again with AI" : "Write with AI"}
          </Button>
        ) : null}
        {actions.submit ? (
          <Button size="sm" variant="outline" onClick={() => act.mutate({ what: "submit" })} disabled={act.isPending}>
            Ask for approval
          </Button>
        ) : null}
        {actions.approve ? (
          <Button size="sm" onClick={() => act.mutate({ what: "approve" })} disabled={act.isPending}>
            <Check /> Approve
          </Button>
        ) : null}
        {actions.copy ? (
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              void navigator.clipboard.writeText(item.body).then(() => {
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              });
            }}
          >
            {copied ? <Check /> : <Copy />} {copied ? "Copied" : "Copy text"}
          </Button>
        ) : null}
      </div>
      {actions.publish ? (
        <form
          className="flex flex-wrap items-end gap-2 rounded-md border p-3"
          onSubmit={(e) => {
            e.preventDefault();
            act.mutate({ what: "published", body: { url: url || null } });
          }}
        >
          <Field label="After you post it yourself: link to the post (optional)">
            <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.linkedin.com/posts/…" />
          </Field>
          <Button type="submit" size="sm" disabled={act.isPending}>
            Mark as published
          </Button>
        </form>
      ) : null}
      {item.published_at ? (
        <p className="text-sm text-muted-foreground">
          Published {formatDateTime(item.published_at)}{" "}
          {item.published_url ? (
            <a className="underline" href={item.published_url} target="_blank" rel="noreferrer noopener">
              view post
            </a>
          ) : null}
        </p>
      ) : null}
      <p className="text-xs text-muted-foreground">Content Studio never posts anywhere. Copy approved text and post it yourself.</p>
    </div>
  );
}

function CalendarView({ items, onOpen }: { items: ContentItem[]; onOpen: (id: string) => void }) {
  const today = new Date().toISOString().slice(0, 10);
  const weeks = calendarWeeks(today, 6);
  return (
    <div className="grid grid-cols-7 gap-1 text-xs" data-testid="content-calendar">
      {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => (
        <div key={d} className="px-1 font-medium text-muted-foreground">
          {d}
        </div>
      ))}
      {weeks.flat().map((day) => (
        <div key={day} className={cn("min-h-20 rounded-md border p-1", day === today && "border-primary")}>
          <div className="text-muted-foreground">{day.slice(8)}</div>
          {items
            .filter((i) => i.planned_for === day)
            .map((i) => (
              <button key={i.id} type="button" onClick={() => onOpen(i.id)} className="mt-1 block w-full truncate rounded bg-muted px-1 text-left" title={i.title}>
                <Badge variant={STATUS_VARIANT[i.status]} className="mr-1 px-1 py-0">
                  {i.status[0]?.toUpperCase()}
                </Badge>
                {i.title}
              </button>
            ))}
        </div>
      ))}
    </div>
  );
}

// Content Studio (CS-01..CS-03).
export default function ContentPage() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const canWrite = can(me, "content", "W");
  const canApprove = can(me, "content", "A");
  const [status, setStatus] = useState("");
  const [view, setView] = useState<"list" | "calendar">("list");
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const list = useQuery({
    queryKey: ["content", status],
    queryFn: () => api<Page<ContentItem>>("/content", { query: { status, page_size: 100 } }),
    refetchInterval: (q) => (q.state.data?.items.some((i) => i.ai_status === "pending") ? 4000 : false),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["content"] });
  const current = list.data?.items.find((i) => i.id === open);
  return (
    <>
      <PageHeader
        title="Content Studio"
        description="LinkedIn posts, newsletter items and client advisories drafted from regulatory items, anonymised case studies and product updates. Approved text is copied and posted by hand."
        actions={
          <>
            <ExportButton entity="content" query={{ status }} />
            {canWrite ? (
            <Button onClick={() => setAdding(true)}>
              <Plus /> New idea
            </Button>
          ) : null}
          </>
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Button size="sm" variant={view === "list" ? "default" : "ghost"} onClick={() => setView("list")}>
          List
        </Button>
        <Button size="sm" variant={view === "calendar" ? "default" : "ghost"} onClick={() => setView("calendar")}>
          Calendar
        </Button>
        <Select className="w-44" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status filter">
          <option value="">All statuses</option>
          {CONTENT_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
      </div>
      <ErrorText error={list.error} />
      {list.isLoading ? <Loading /> : null}
      {view === "calendar" ? (
        <Card>
          <CardContent className="pt-5">
            <CalendarView items={list.data?.items ?? []} onOpen={setOpen} />
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>{list.data?.total ?? 0} items</CardTitle>
            <CardDescription>idea → draft → approved → published</CardDescription>
          </CardHeader>
          <CardContent>
            {list.data?.items.length ? (
              <div className="grid gap-2">
                {list.data.items.map((i) => (
                  <button
                    key={i.id}
                    type="button"
                    onClick={() => setOpen(i.id)}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3 text-left text-sm hover:bg-muted"
                    data-testid="content-row"
                  >
                    <span className="font-medium" dir="auto">
                      {i.title}
                    </span>
                    <span className="flex items-center gap-2 text-muted-foreground">
                      {contentTypeLabel(i.type)}
                      {i.planned_for ? ` · ${formatDate(i.planned_for)}` : ""}
                      <Badge variant={STATUS_VARIANT[i.status]}>{i.status}</Badge>
                    </span>
                  </button>
                ))}
              </div>
            ) : (
              <Empty>No content yet.</Empty>
            )}
          </CardContent>
        </Card>
      )}
      <Dialog open={adding} onClose={() => setAdding(false)} title="New content idea">
        <NewItem
          onDone={(item) => {
            setAdding(false);
            refresh();
            setOpen(item.id);
          }}
        />
      </Dialog>
      <Dialog open={!!current} onClose={() => setOpen(null)} title={current?.title ?? ""} className="max-w-3xl">
        {current ? <ItemEditor key={`${current.id}-${current.updated_at}`} item={current} canWrite={canWrite} canApprove={canApprove} onChanged={refresh} /> : null}
      </Dialog>
    </>
  );
}
