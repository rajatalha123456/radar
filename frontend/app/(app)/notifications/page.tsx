"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { api, type Notification, type Page } from "@/lib/api";
import { cn, formatDateTime } from "@/lib/utils";

export default function NotificationsPage() {
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["notifications", "all"],
    queryFn: () => api<Page<Notification>>("/notifications", { query: { page_size: 100 } }),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["notifications"] });
  const read = useMutation({
    mutationFn: (id: string) => api(`/notifications/${id}/read`, { method: "POST" }),
    onSuccess: refresh,
  });
  const readAll = useMutation({
    mutationFn: () => api("/notifications/read-all", { method: "POST" }),
    onSuccess: refresh,
  });

  return (
    <>
      <PageHeader
        title="Notifications"
        description="In-app alerts. Choose which ones also go to email or Telegram in your profile."
        actions={
          <Button variant="outline" onClick={() => readAll.mutate()}>
            Mark all as read
          </Button>
        }
      />
      <Card>
        <CardContent className="pt-5">
          {list.isLoading ? <Loading /> : null}
          <ErrorText error={list.error} />
          {list.data && list.data.items.length === 0 ? <Empty>No notifications yet.</Empty> : null}
          <ul className="divide-y divide-border">
            {list.data?.items.map((n) => (
              <li key={n.id} className={cn("flex items-start justify-between gap-4 py-3", !n.read_at && "font-medium")}>
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    {!n.read_at ? <span className="size-2 shrink-0 rounded-full bg-primary" /> : null}
                    {n.link ? (
                      <Link href={n.link} onClick={() => !n.read_at && read.mutate(n.id)} className="hover:underline">
                        {n.title}
                      </Link>
                    ) : (
                      <span>{n.title}</span>
                    )}
                    <Badge variant="secondary">{n.type}</Badge>
                  </div>
                  {n.body ? <p className="mt-1 text-sm font-normal text-muted-foreground">{n.body}</p> : null}
                  <p className="mt-1 text-xs font-normal text-muted-foreground">{formatDateTime(n.created_at)}</p>
                </div>
                {!n.read_at ? (
                  <Button size="sm" variant="ghost" onClick={() => read.mutate(n.id)}>
                    Mark read
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </>
  );
}
