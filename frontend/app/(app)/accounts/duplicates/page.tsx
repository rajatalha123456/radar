"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import type { DuplicatePair } from "@/lib/accounts";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";

function Pairs({ kind }: { kind: "accounts" | "contacts" }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "accounts", "W");
  const pairs = useQuery({
    queryKey: [kind, "duplicates"],
    queryFn: () => api<DuplicatePair[]>(`/${kind}/duplicates`),
  });
  const merge = useMutation({
    mutationFn: ({ keep, drop }: { keep: string; drop: string }) =>
      api(`/${kind}/merge`, { method: "POST", body: { target_id: keep, source_ids: [drop] } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: [kind] }),
  });
  const href = (id: string) => (kind === "accounts" ? `/accounts/${id}` : null);
  const label = (r: { id: string; name: string }) => {
    const h = href(r.id);
    return h ? (
      <Link href={h} className="font-medium hover:underline" dir="auto">
        {r.name}
      </Link>
    ) : (
      <span className="font-medium" dir="auto">
        {r.name}
      </span>
    );
  };
  return (
    <Card>
      <CardHeader>
        <CardTitle>{kind === "accounts" ? "Accounts" : "Contacts"}</CardTitle>
        <CardDescription>
          Merging moves contacts, opportunities, tasks, interactions and signals to the record you keep. The other record is kept as a
          merged alias, so later imports still find it.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ErrorText error={pairs.error ?? merge.error} />
        {pairs.isLoading ? (
          <Loading />
        ) : pairs.data?.length ? (
          <ul className="grid gap-2">
            {pairs.data.map((p) => (
              <li key={`${p.a.id}-${p.b.id}`} data-testid="duplicate-pair" className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  {label(p.a)} <span className="text-muted-foreground">and</span> {label(p.b)}
                  <Badge variant="secondary">{p.reason}</Badge>
                  <span className="text-xs text-muted-foreground">{Math.round(p.score * 100)}% alike</span>
                </div>
                {canWrite ? (
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" disabled={merge.isPending} onClick={() => merge.mutate({ keep: p.a.id, drop: p.b.id })}>
                      Keep “{p.a.name}”
                    </Button>
                    <Button size="sm" variant="outline" disabled={merge.isPending} onClick={() => merge.mutate({ keep: p.b.id, drop: p.a.id })}>
                      Keep “{p.b.name}”
                    </Button>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <Empty>No likely duplicates found.</Empty>
        )}
      </CardContent>
    </Card>
  );
}

// Possible duplicates (AM-10) with a one-click merge.
export default function DuplicatesPage() {
  return (
    <>
      <PageHeader title="Possible duplicates" description="Records with similar names, e-mails or phone numbers." />
      <div className="grid gap-4">
        <Pairs kind="accounts" />
        <Pairs kind="contacts" />
      </div>
    </>
  );
}
