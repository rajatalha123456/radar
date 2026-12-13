"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type AuditEntry, type Page, type User } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";

const ACTIONS = ["", "create", "update", "delete", "login", "login_failed", "logout"];

function Changes({ entry }: { entry: AuditEntry }) {
  const keys = Array.from(new Set([...Object.keys(entry.before ?? {}), ...Object.keys(entry.after ?? {})]));
  if (!keys.length) return <span className="text-muted-foreground">—</span>;
  return (
    <ul className="grid gap-0.5 text-xs">
      {keys.slice(0, 6).map((k) => (
        <li key={k} className="truncate">
          <span className="font-medium">{k}</span>:{" "}
          {entry.before && k in entry.before ? (
            <span className="text-destructive line-through">{JSON.stringify(entry.before[k])}</span>
          ) : null}{" "}
          {entry.after && k in entry.after ? <span className="text-success">{JSON.stringify(entry.after[k])}</span> : null}
        </li>
      ))}
      {keys.length > 6 ? <li className="text-muted-foreground">+{keys.length - 6} more</li> : null}
    </ul>
  );
}

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [entityType, setEntityType] = useState("");
  const [page, setPage] = useState(1);
  const users = useQuery({
    queryKey: ["users"],
    queryFn: () => api<Page<User>>("/users", { query: { page_size: 100 } }),
  });
  const audit = useQuery({
    queryKey: ["audit", action, entityType, page],
    queryFn: () =>
      api<Page<AuditEntry>>("/audit", { query: { action, entity_type: entityType, page, page_size: 50 } }),
  });
  const userName = (id: string | null) =>
    id ? (users.data?.items.find((u) => u.id === id)?.name ?? id.slice(0, 8)) : "system";

  return (
    <>
      <PageHeader title="Audit log" description="Every write, approval, outbound send and login." />
      <div className="mb-4 flex flex-wrap gap-2">
        <Select className="max-w-48" value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }}>
          {ACTIONS.map((a) => (
            <option key={a} value={a}>
              {a || "All actions"}
            </option>
          ))}
        </Select>
        <Input
          className="max-w-48"
          placeholder="Entity type, e.g. kb_items"
          value={entityType}
          onChange={(e) => { setEntityType(e.target.value); setPage(1); }}
        />
      </div>
      <Card>
        <CardContent className="pt-5">
          {audit.isLoading ? (
            <Loading />
          ) : audit.data?.items.length ? (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>When</TH>
                    <TH>User</TH>
                    <TH>Action</TH>
                    <TH>Entity</TH>
                    <TH>Changes</TH>
                    <TH>IP</TH>
                  </TR>
                </THead>
                <TBody>
                  {audit.data.items.map((e) => (
                    <TR key={e.id}>
                      <TD className="whitespace-nowrap text-xs">{formatDateTime(e.at)}</TD>
                      <TD className="text-xs">{userName(e.user_id)}</TD>
                      <TD>
                        <Badge variant={e.action === "login_failed" || e.action === "delete" ? "destructive" : "secondary"}>
                          {e.action}
                        </Badge>
                      </TD>
                      <TD className="text-xs">
                        {e.entity_type ?? "—"}
                        {e.entity_id ? <span className="block text-muted-foreground">{e.entity_id.slice(0, 8)}</span> : null}
                      </TD>
                      <TD className="max-w-md">
                        <Changes entry={e} />
                      </TD>
                      <TD className="text-xs">{e.ip ?? "—"}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
              <div className="mt-4 flex items-center justify-between text-sm">
                <span className="text-muted-foreground">{audit.data.total} entries</span>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                    Previous
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={page * audit.data.page_size >= audit.data.total}
                    onClick={() => setPage(page + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </>
          ) : (
            <Empty>No entries.</Empty>
          )}
          <ErrorText error={audit.error} />
        </CardContent>
      </Card>
    </>
  );
}
