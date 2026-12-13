"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, RefreshCw, Trash2 } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";

import { KBForm, type KBFormValues } from "@/components/kb-form";
import { SectorBadges } from "@/components/sector-picker";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { api, type KBItem } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { formatDate, formatDateTime, kbTypeLabel } from "@/lib/utils";

export default function KBItemPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [editing, setEditing] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const canWrite = can(me, "knowledge_base", "W");

  const item = useQuery({ queryKey: ["kb", "item", id], queryFn: () => api<KBItem>(`/kb/items/${id}`) });
  const refresh = (data: KBItem) => {
    qc.setQueryData(["kb", "item", id], data);
    qc.invalidateQueries({ queryKey: ["kb", "items"] });
  };
  const update = useMutation({
    mutationFn: (values: KBFormValues) => api<KBItem>(`/kb/items/${id}`, { method: "PATCH", body: values }),
    onSuccess: (data) => {
      refresh(data);
      setEditing(false);
    },
  });
  const reembed = useMutation({
    mutationFn: () => api<KBItem>(`/kb/items/${id}/reembed`, { method: "POST" }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => api(`/kb/items/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["kb"] });
      router.replace("/kb");
    },
  });

  if (item.isLoading) return <Loading />;
  if (!item.data) return <ErrorText error={item.error} />;
  const kb = item.data;

  return (
    <>
      <PageHeader
        title={kb.title}
        description={kbTypeLabel(kb.type)}
        actions={
          canWrite ? (
            <>
              <Button variant="outline" onClick={() => reembed.mutate()} disabled={reembed.isPending}>
                <RefreshCw /> Re-index
              </Button>
              <Button variant="outline" onClick={() => setEditing(true)}>
                Edit
              </Button>
              <Button variant="destructive" onClick={() => setConfirmDelete(true)}>
                <Trash2 /> Delete
              </Button>
            </>
          ) : null
        }
      />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Content</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="whitespace-pre-wrap text-sm leading-relaxed" dir="auto">
              {kb.body || "—"}
            </p>
            {Object.entries(kb.attributes).filter(([, v]) => v).length ? (
              <dl className="mt-4 grid gap-2 text-sm">
                {Object.entries(kb.attributes)
                  .filter(([, v]) => v)
                  .map(([k, v]) => (
                    <div key={k}>
                      <dt className="font-medium capitalize">{k.replace(/_/g, " ")}</dt>
                      <dd className="text-muted-foreground" dir="auto">
                        {String(v)}
                      </dd>
                    </div>
                  ))}
              </dl>
            ) : null}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Details</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 text-sm">
            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Search index</span>
              <StatusBadge status={kb.embedding_status} />
            </div>
            {kb.embedding_status === "waiting_quota" ? (
              <p className="text-xs text-warning">Waiting for AI quota; it will be indexed after the daily reset.</p>
            ) : null}
            <div>
              <p className="mb-1 text-muted-foreground">Sectors</p>
              <SectorBadges slugs={kb.sectors} />
            </div>
            {[
              ["Technologies", kb.technologies],
              ["Keywords", kb.keywords],
            ].map(([label, values]) => (
              <div key={label as string}>
                <p className="mb-1 text-muted-foreground">{label as string}</p>
                <div className="flex flex-wrap gap-1">
                  {(values as string[]).length ? (
                    (values as string[]).map((v) => (
                      <Badge key={v} variant="secondary">
                        {v}
                      </Badge>
                    ))
                  ) : (
                    <span>—</span>
                  )}
                </div>
              </div>
            ))}
            {kb.issue_date || kb.expiry_date ? (
              <p>
                <span className="text-muted-foreground">Valid: </span>
                {formatDate(kb.issue_date)} → {formatDate(kb.expiry_date)}
              </p>
            ) : null}
            {kb.is_nda ? <Badge variant="warning">NDA: client name hidden</Badge> : null}
            <p className="text-xs text-muted-foreground">Updated {formatDateTime(kb.updated_at)}</p>
            {kb.file_id ? (
              <Button asChild variant="outline" size="sm">
                <a href={`/api/v1/files/${kb.file_id}`}>
                  <Download /> Original file
                </a>
              </Button>
            ) : null}
            <ErrorText error={reembed.error} />
          </CardContent>
        </Card>
      </div>
      <Dialog open={editing} onClose={() => setEditing(false)} title="Edit item" className="max-w-2xl">
        <KBForm initial={kb} submitLabel="Save" pending={update.isPending} error={update.error} onSubmit={(v) => update.mutate(v)} />
      </Dialog>
      <Dialog open={confirmDelete} onClose={() => setConfirmDelete(false)} title="Delete this item?">
        <p className="mb-4 text-sm">It is removed from search and AI context. The audit log keeps a record.</p>
        <ErrorText error={remove.error} />
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setConfirmDelete(false)}>
            Cancel
          </Button>
          <Button variant="destructive" onClick={() => remove.mutate()} disabled={remove.isPending}>
            Delete
          </Button>
        </div>
      </Dialog>
    </>
  );
}
