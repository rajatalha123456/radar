"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { List } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { DaysLeftBadge, ScoreBadge } from "@/components/tender-badges";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Select, Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { type BoardColumn, stageLabel, type Tender, type TenderListItem } from "@/lib/tenders";
import { cn } from "@/lib/utils";

type Move = { tender: TenderListItem; to: string };

// TR-07 pipeline board. Drag a card to another column to change its stage (a reason is required).
export default function TenderBoardPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "tenders", "W");
  const [minScore, setMinScore] = useState("");
  const [dragging, setDragging] = useState<TenderListItem | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [move, setMove] = useState<Move | null>(null);
  const [reason, setReason] = useState("");

  const board = useQuery({
    queryKey: ["tenders", "board", minScore],
    queryFn: () =>
      api<BoardColumn[]>("/tenders/board", { query: { min_score: minScore || undefined, per_stage: 50 } }),
  });
  const change = useMutation({
    mutationFn: (m: Move) =>
      api<Tender>(`/tenders/${m.tender.id}/stage`, { method: "POST", body: { stage: m.to, reason } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tenders"] });
      setMove(null);
      setReason("");
    },
  });

  const drop = (stage: string) => {
    setOver(null);
    if (dragging && dragging.stage !== stage) {
      change.reset();
      setMove({ tender: dragging, to: stage });
    }
    setDragging(null);
  };

  return (
    <>
      <PageHeader
        title="Tender board"
        description={canWrite ? "Drag a card to change its stage." : "Tenders by stage, soonest closing first."}
        actions={
          <>
            <Select value={minScore} onChange={(e) => setMinScore(e.target.value)} aria-label="Minimum score" className="w-36">
              <option value="">Any score</option>
              <option value="70">70+</option>
              <option value="40">40+</option>
            </Select>
            <Button variant="outline" asChild>
              <Link href="/tenders">
                <List /> List
              </Link>
            </Button>
          </>
        }
      />
      {board.isLoading ? <Loading /> : null}
      <ErrorText error={board.error} />
      <div className="flex gap-3 overflow-x-auto pb-4">
        {board.data?.map((col) => (
          <section
            key={col.stage}
            aria-label={stageLabel(col.stage)}
            onDragOver={(e) => {
              if (!canWrite) return;
              e.preventDefault();
              setOver(col.stage);
            }}
            onDragLeave={() => setOver((s) => (s === col.stage ? null : s))}
            onDrop={(e) => {
              e.preventDefault();
              drop(col.stage);
            }}
            className={cn(
              "flex w-64 shrink-0 flex-col rounded-lg border border-border bg-muted/40",
              over === col.stage && "ring-2 ring-primary",
            )}
          >
            <header className="flex items-center justify-between px-3 py-2 text-sm font-medium">
              {stageLabel(col.stage)}
              <span className="text-xs text-muted-foreground">{col.total}</span>
            </header>
            <div className="grid max-h-[70vh] gap-2 overflow-y-auto p-2">
              {col.items.map((t) => (
                <article
                  key={t.id}
                  draggable={canWrite}
                  onDragStart={() => setDragging(t)}
                  onDragEnd={() => setDragging(null)}
                  className={cn(
                    "rounded-md border border-border bg-card p-2.5 text-sm shadow-xs",
                    canWrite && "cursor-grab active:cursor-grabbing",
                  )}
                >
                  <Link href={`/tenders/${t.id}`} className="line-clamp-3 font-medium hover:underline" dir="auto">
                    {t.title}
                  </Link>
                  <p className="mt-1 truncate text-xs text-muted-foreground" dir="auto">
                    {t.agency_name ?? "Unknown agency"}
                  </p>
                  <div className="mt-2 flex items-center justify-between gap-2">
                    <ScoreBadge score={t.score} />
                    <DaysLeftBadge days={t.days_left} />
                  </div>
                </article>
              ))}
              {col.total > col.items.length ? (
                <p className="px-1 text-xs text-muted-foreground">+{col.total - col.items.length} more in the list view</p>
              ) : null}
            </div>
          </section>
        ))}
      </div>
      <Dialog
        open={move !== null}
        onClose={() => setMove(null)}
        title={move ? `Move to ${stageLabel(move.to)}` : "Move"}
      >
        {move ? (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              change.mutate(move);
            }}
          >
            <p className="text-sm" dir="auto">
              {move.tender.title}
            </p>
            <Field label="Reason" hint="Saved in the tender's timeline.">
              <Textarea required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
            <ErrorText error={change.error} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setMove(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={change.isPending}>
                Move
              </Button>
            </div>
          </form>
        ) : null}
      </Dialog>
    </>
  );
}
