"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";

import { TaskList } from "@/components/tasks";
import { DaysLeftBadge, ScoreBadge } from "@/components/tender-badges";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, Loading, PageHeader } from "@/components/ui/feedback";
import { api, type KBItem, type Notification, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import type { Task } from "@/lib/accounts";
import { usePeople } from "@/lib/people";
import { can } from "@/lib/permissions";
import type { RegulatoryListItem } from "@/lib/regulatory";
import type { TenderListItem, TodayTenders } from "@/lib/tenders";
import { daysUntil, formatDate, formatDateTime } from "@/lib/utils";

function TenderList({ items, empty }: { items: TenderListItem[]; empty: string }) {
  if (items.length === 0) return <Empty>{empty}</Empty>;
  return (
    <ul className="grid gap-3">
      {items.map((t) => (
        <li key={t.id} className="flex items-start justify-between gap-3 text-sm">
          <div className="min-w-0">
            <Link href={`/tenders/${t.id}`} className="line-clamp-2 font-medium hover:underline" dir="auto">
              {t.title}
            </Link>
            <p className="truncate text-xs text-muted-foreground" dir="auto">
              {t.agency_name ?? "Unknown agency"}
            </p>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1">
            <ScoreBadge score={t.score} />
            <DaysLeftBadge days={t.days_left} />
          </div>
        </li>
      ))}
    </ul>
  );
}

// "Today" screen: tender widgets (Phase 1), notifications and expiring company documents.
// Phase 2 adds my tasks and regulatory notices to act on; inquiries and proposals come in Phase 3.
export default function TodayPage() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const people = usePeople();
  const tasks = useQuery({
    queryKey: ["tasks", "today"],
    queryFn: () => api<Page<Task>>("/tasks", { query: { mine: true, status: "open", page_size: 10 } }),
  });
  const regulatory = useQuery({
    queryKey: ["regulatory", "today"],
    queryFn: () => api<Page<RegulatoryListItem>>("/regulatory", { query: { status: "new", sort: "-score", min_score: 40, page_size: 5 } }),
    enabled: can(me, "regulatory", "R"),
  });
  const notifications = useQuery({
    queryKey: ["notifications", "today"],
    queryFn: () => api<Page<Notification>>("/notifications", { query: { unread: true, page_size: 8 } }),
  });
  const expiring = useQuery({
    queryKey: ["kb", "expiring"],
    queryFn: () => api<KBItem[]>("/kb/expiring"),
    enabled: can(me, "knowledge_base", "R"),
  });
  const tenders = useQuery({
    queryKey: ["tenders", "today"],
    queryFn: () => api<TodayTenders>("/tenders/today"),
    enabled: can(me, "tenders", "R"),
  });

  return (
    <>
      <PageHeader title={`Good day${me ? `, ${me.name.split(" ")[0]}` : ""}`} description="What needs your attention today." />
      <div className="grid gap-6 lg:grid-cols-2">
        {can(me, "tenders", "R") ? (
          <>
            <Card>
              <CardHeader>
                <CardTitle>New high-score tenders</CardTitle>
                <CardDescription>
                  Found in the last 3 days with a score of 70 or more.{" "}
                  {tenders.data ? (
                    <Link href="/tenders?mine=1" className="hover:underline">
                      You own {tenders.data.my_open_tenders} open tender{tenders.data.my_open_tenders === 1 ? "" : "s"}.
                    </Link>
                  ) : null}
                </CardDescription>
              </CardHeader>
              <CardContent>
                {tenders.isLoading ? (
                  <Loading />
                ) : (
                  <TenderList items={tenders.data?.high_score ?? []} empty="No new high-score tenders." />
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Deadlines this week</CardTitle>
                <CardDescription>Tenders you are working on that close in the next 7 days.</CardDescription>
              </CardHeader>
              <CardContent>
                {tenders.isLoading ? (
                  <Loading />
                ) : (
                  <TenderList items={tenders.data?.deadlines_this_week ?? []} empty="No deadlines this week." />
                )}
              </CardContent>
            </Card>
          </>
        ) : null}
        <Card>
          <CardHeader>
            <CardTitle>My tasks</CardTitle>
            <CardDescription>
              Open follow-ups assigned to you.{" "}
              <Link href="/tasks" className="text-primary hover:underline">
                All tasks
              </Link>
            </CardDescription>
          </CardHeader>
          <CardContent>
            {tasks.isLoading ? (
              <Loading />
            ) : (
              <TaskList tasks={tasks.data?.items ?? []} people={people.data ?? []} onChanged={() => qc.invalidateQueries({ queryKey: ["tasks"] })} showLink />
            )}
          </CardContent>
        </Card>
        {can(me, "regulatory", "R") ? (
          <Card>
            <CardHeader>
              <CardTitle>Regulatory notices to act on</CardTitle>
              <CardDescription>New notices with an opportunity score of 40 or more.</CardDescription>
            </CardHeader>
            <CardContent>
              {regulatory.isLoading ? (
                <Loading />
              ) : regulatory.data?.items.length ? (
                <ul className="grid gap-3">
                  {regulatory.data.items.map((r) => (
                    <li key={r.id} className="flex items-start justify-between gap-3 text-sm">
                      <div className="min-w-0">
                        <Link href={`/regulatory/${r.id}`} className="font-medium hover:underline" dir="auto">
                          {r.title}
                        </Link>
                        <p className="text-xs text-muted-foreground">
                          {r.regulator} · {formatDate(r.published_at ?? r.created_at)}
                        </p>
                      </div>
                      <ScoreBadge score={r.opportunity_score} />
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty>No new notices to review.</Empty>
              )}
            </CardContent>
          </Card>
        ) : null}
        <Card>
          <CardHeader>
            <CardTitle>Unread notifications</CardTitle>
            <CardDescription>Alerts sent to you by the system.</CardDescription>
          </CardHeader>
          <CardContent>
            {notifications.isLoading ? (
              <Loading />
            ) : notifications.data?.items.length ? (
              <ul className="grid gap-3">
                {notifications.data.items.map((n) => (
                  <li key={n.id} className="text-sm">
                    <Link href={n.link ?? "/notifications"} className="font-medium hover:underline">
                      {n.title}
                    </Link>
                    <p className="text-xs text-muted-foreground">{formatDateTime(n.created_at)}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty>You are all caught up.</Empty>
            )}
          </CardContent>
        </Card>
        {can(me, "knowledge_base", "R") ? (
          <Card>
            <CardHeader>
              <CardTitle>Company documents expiring soon</CardTitle>
              <CardDescription>Renew these before they are needed for a tender (KB-04).</CardDescription>
            </CardHeader>
            <CardContent>
              {expiring.isLoading ? (
                <Loading />
              ) : expiring.data?.length ? (
                <ul className="grid gap-3">
                  {expiring.data.map((doc) => {
                    const days = doc.expiry_date ? daysUntil(doc.expiry_date) : 0;
                    return (
                      <li key={doc.id} className="flex items-center justify-between gap-3 text-sm">
                        <Link href={`/kb/${doc.id}`} className="font-medium hover:underline">
                          {doc.title}
                        </Link>
                        <Badge variant={days < 0 ? "destructive" : days <= 7 ? "warning" : "secondary"}>
                          {days < 0 ? `expired ${formatDate(doc.expiry_date)}` : `${days} days`}
                        </Badge>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <Empty>No documents expire in the next 30 days.</Empty>
              )}
            </CardContent>
          </Card>
        ) : null}
      </div>
    </>
  );
}
