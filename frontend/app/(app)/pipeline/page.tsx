"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Columns3, List } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ExportButton } from "@/components/export-button";
import { SectorSelect } from "@/components/sector-picker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import {
  formatOppValue,
  groupByStage,
  moveCard,
  OPP_SOURCES,
  OPP_STAGES,
  type Opportunity,
  oppStageLabel,
  personName,
  type Pipeline,
} from "@/lib/accounts";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { usePeople } from "@/lib/people";
import { can } from "@/lib/permissions";
import { formatMoney, humanize } from "@/lib/tenders";
import { cn, formatDate } from "@/lib/utils";

type Move = { id: string; stage: string; position: number; lost_reason?: string };

// Pipeline (AM-05, AM-11): Kanban with drag and drop, and a list view, with value totals.
export default function PipelinePage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const people = usePeople();
  const canWrite = can(me, "accounts", "W");
  const [view, setView] = useState<"board" | "list">("board");
  const [filters, setFilters] = useState({ q: "", owner_id: "", sector: "", source: "" });
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [lost, setLost] = useState<{ id: string; position: number } | null>(null);
  const [reason, setReason] = useState("");
  const key = ["opportunities", filters];

  const pipeline = useQuery({
    queryKey: key,
    queryFn: () => api<Pipeline>("/opportunities", { query: filters }),
    placeholderData: (prev) => prev,
  });

  const move = useMutation({
    mutationFn: (m: Move) =>
      api<Opportunity>(`/opportunities/${m.id}/stage`, {
        method: "POST",
        body: { stage: m.stage, position: m.position, lost_reason: m.lost_reason },
      }),
    onMutate: async (m) => {
      await qc.cancelQueries({ queryKey: key });
      const previous = qc.getQueryData<Pipeline>(key);
      if (previous) qc.setQueryData<Pipeline>(key, { ...previous, items: moveCard(previous.items, m.id, m.stage, m.position - 1) });
      return { previous };
    },
    onError: (_e, _m, ctx) => {
      if (ctx?.previous) qc.setQueryData(key, ctx.previous);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["opportunities"] }),
  });

  const drop = (stage: string, index: number) => {
    const id = dragging;
    setDragging(null);
    setOver(null);
    if (!id || !canWrite) return;
    const card = pipeline.data?.items.find((o) => o.id === id);
    if (!card) return;
    if (stage === "lost" && card.stage !== "lost" && !card.lost_reason) {
      setLost({ id, position: index + 1 });
      return;
    }
    move.mutate({ id, stage, position: index + 1 });
  };

  const columns = groupByStage(pipeline.data?.items ?? []);
  const totals = pipeline.data?.totals ?? {};
  const set = (patch: Partial<typeof filters>) => setFilters({ ...filters, ...patch });

  return (
    <>
      <PageHeader
        title="Pipeline"
        description="Opportunities by stage. Drag a card to move it; the move is logged on the account timeline. Open a card for its workspace."
        actions={
          <>
            <ExportButton entity="opportunities" query={{ q: filters.q }} />
          <div className="flex rounded-md border border-border">
            <Button variant={view === "board" ? "secondary" : "ghost"} size="sm" onClick={() => setView("board")} aria-pressed={view === "board"}>
              <Columns3 /> Board
            </Button>
            <Button variant={view === "list" ? "secondary" : "ghost"} size="sm" onClick={() => setView("list")} aria-pressed={view === "list"}>
              <List /> List
            </Button>
          </div>
          </>
        }
      />
      <Card className="mb-4">
        <CardContent className="grid gap-3 pt-5 md:grid-cols-4">
          <Input value={filters.q} onChange={(e) => set({ q: e.target.value })} placeholder="Search opportunities…" aria-label="Search opportunities" dir="auto" />
          <Select value={filters.owner_id} onChange={(e) => set({ owner_id: e.target.value })} aria-label="Owner">
            <option value="">All owners</option>
            {people.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
          <SectorSelect value={filters.sector} onChange={(sector) => set({ sector })} aria-label="Sector" />
          <Select value={filters.source} onChange={(e) => set({ source: e.target.value })} aria-label="Source">
            <option value="">All sources</option>
            {OPP_SOURCES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </Select>
        </CardContent>
      </Card>
      <ErrorText error={pipeline.error ?? move.error} />
      {pipeline.isLoading ? <Loading /> : null}
      {view === "board" ? (
        <div className="flex gap-3 overflow-x-auto pb-4">
          {OPP_STAGES.map((s) => {
            const items = columns[s.value] ?? [];
            const t = totals[s.value];
            return (
              <section
                key={s.value}
                aria-label={`${s.label} column`}
                data-stage={s.value}
                onDragOver={(e) => {
                  if (!canWrite) return;
                  e.preventDefault();
                  setOver(s.value);
                }}
                onDragLeave={() => setOver((o) => (o === s.value ? null : o))}
                onDrop={(e) => {
                  e.preventDefault();
                  drop(s.value, items.length);
                }}
                className={cn(
                  "flex w-64 shrink-0 flex-col rounded-lg border border-border bg-muted/40 p-2",
                  over === s.value ? "ring-2 ring-primary" : "",
                )}
              >
                <header className="mb-2 px-1">
                  <h2 className="flex items-center justify-between text-sm font-semibold">
                    {s.label} <Badge variant="secondary">{items.length}</Badge>
                  </h2>
                  {t ? (
                    <p className="text-xs text-muted-foreground">
                      {Number(t.PKR) ? formatMoney(t.PKR, "PKR") : null}
                      {Number(t.PKR) && Number(t.USD) ? " · " : null}
                      {Number(t.USD) ? formatMoney(t.USD, "USD") : null}
                      {!Number(t.PKR) && !Number(t.USD) ? "No value yet" : null}
                    </p>
                  ) : null}
                </header>
                <ol className="grid min-h-16 gap-2">
                  {items.map((o, index) => (
                    <li
                      key={o.id}
                      draggable={canWrite}
                      data-testid="opportunity-card"
                      onDragStart={(e) => {
                        e.dataTransfer.setData("text/plain", o.id);
                        e.dataTransfer.effectAllowed = "move";
                        setDragging(o.id);
                      }}
                      onDragEnd={() => setDragging(null)}
                      onDragOver={(e) => {
                        if (canWrite) e.preventDefault();
                      }}
                      onDrop={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        drop(s.value, index);
                      }}
                      className={cn(
                        "rounded-md border border-border bg-background p-2 text-sm shadow-xs",
                        canWrite ? "cursor-grab" : "",
                        dragging === o.id ? "opacity-50" : "",
                      )}
                    >
                      <Link href={`/pipeline/${o.id}`} className="block font-medium hover:underline" dir="auto" draggable={false}>
                        {o.title}
                      </Link>
                      <Link href={`/accounts/${o.account_id}`} className="text-xs text-muted-foreground hover:underline" dir="auto">
                        {o.account_name}
                      </Link>
                      <div className="mt-1 flex items-center justify-between text-xs">
                        <span>{formatOppValue(o)}</span>
                        <span className="text-muted-foreground">{o.probability ?? 0}%</span>
                      </div>
                      {canWrite ? (
                        <Select
                          className="mt-2 h-7 text-xs"
                          value={o.stage}
                          aria-label={`Stage of ${o.title}`}
                          onChange={(e) => {
                            const stage = e.target.value;
                            if (stage === "lost" && !o.lost_reason) setLost({ id: o.id, position: 1 });
                            else move.mutate({ id: o.id, stage, position: (columns[stage]?.length ?? 0) + 1 });
                          }}
                        >
                          {OPP_STAGES.map((st) => (
                            <option key={st.value} value={st.value}>
                              {st.label}
                            </option>
                          ))}
                        </Select>
                      ) : null}
                    </li>
                  ))}
                </ol>
              </section>
            );
          })}
        </div>
      ) : (
        <Card>
          <CardContent className="pt-5">
            {pipeline.data?.items.length ? (
              <Table>
                <THead>
                  <TR className="hover:bg-transparent">
                    <TH>Opportunity</TH>
                    <TH>Account</TH>
                    <TH>Stage</TH>
                    <TH>Value</TH>
                    <TH>Probability</TH>
                    <TH>Expected close</TH>
                    <TH>Source</TH>
                    <TH>Owner</TH>
                  </TR>
                </THead>
                <TBody>
                  {pipeline.data.items.map((o) => (
                    <TR key={o.id}>
                      <TD className="font-medium" dir="auto">
                        <Link href={`/pipeline/${o.id}`} className="hover:underline">
                          {o.title}
                        </Link>
                      </TD>
                      <TD>
                        <Link href={`/accounts/${o.account_id}`} className="hover:underline" dir="auto">
                          {o.account_name}
                        </Link>
                      </TD>
                      <TD>{oppStageLabel(o.stage)}</TD>
                      <TD>{formatOppValue(o)}</TD>
                      <TD>{o.probability ?? 0}%</TD>
                      <TD>{formatDate(o.expected_close)}</TD>
                      <TD>{humanize(o.source)}</TD>
                      <TD>{personName(o.owner_id, people.data)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            ) : (
              <Empty>No opportunities match these filters.</Empty>
            )}
          </CardContent>
        </Card>
      )}
      <Dialog open={lost !== null} onClose={() => setLost(null)} title="Why was it lost?">
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (lost) move.mutate({ id: lost.id, stage: "lost", position: lost.position, lost_reason: reason });
            setLost(null);
            setReason("");
          }}
        >
          <Field label="Reason" hint="Price, timing, competitor, no budget…">
            <Textarea required minLength={3} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <div className="flex justify-end">
            <Button type="submit">Mark as lost</Button>
          </div>
        </form>
      </Dialog>
    </>
  );
}
