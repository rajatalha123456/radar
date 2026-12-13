"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { ScoreBadge } from "@/components/tender-badges";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import { type CalendarEntry, groupByMonth, monthLabel } from "@/lib/regulatory";
import { cn, daysUntil, formatDate } from "@/lib/utils";

function isoDay(offset: number): string {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return d.toISOString().slice(0, 10);
}

// Compliance calendar (RW-06): deadlines from regulatory notices, grouped by month.
export default function CalendarPage() {
  const [range, setRange] = useState({ start: isoDay(-30), end: isoDay(180) });
  const entries = useQuery({
    queryKey: ["regulatory", "calendar", range],
    queryFn: () => api<CalendarEntry[]>("/regulatory/calendar", { query: range }),
  });
  const groups = groupByMonth(entries.data ?? []);
  return (
    <>
      <PageHeader title="Compliance calendar" description="Deadlines that regulators set for the institutions we serve. Each is a reason to call." />
      <Card className="mb-4">
        <CardContent className="flex flex-wrap gap-4 pt-5">
          <Field label="From">
            <Input type="date" value={range.start} onChange={(e) => setRange({ ...range, start: e.target.value })} />
          </Field>
          <Field label="To">
            <Input type="date" value={range.end} onChange={(e) => setRange({ ...range, end: e.target.value })} />
          </Field>
        </CardContent>
      </Card>
      <ErrorText error={entries.error} />
      {entries.isLoading ? (
        <Loading />
      ) : groups.length ? (
        <div className="grid gap-4">
          {groups.map(([month, list]) => (
            <Card key={month}>
              <CardHeader>
                <CardTitle>{monthLabel(month)}</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="grid gap-2">
                  {list.map((e, i) => {
                    const days = daysUntil(e.date);
                    return (
                      <li key={`${e.item_id}-${i}`} data-testid="calendar-entry" className={cn("grid gap-1 rounded-md border border-border p-3 text-sm", days < 0 ? "opacity-60" : "")}>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold">{formatDate(e.date)}</span>
                          <Badge variant="secondary">{e.regulator}</Badge>
                          {days >= 0 && days <= 14 ? <Badge variant="warning">{days === 0 ? "Today" : `In ${days} days`}</Badge> : null}
                          {days < 0 ? <Badge variant="outline">Passed</Badge> : null}
                          <ScoreBadge score={e.opportunity_score} />
                        </div>
                        <p dir="auto">{e.description}</p>
                        <Link href={`/regulatory/${e.item_id}`} className="text-xs text-primary hover:underline" dir="auto">
                          {e.title}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </CardContent>
            </Card>
          ))}
        </div>
      ) : (
        <Empty>No deadlines in this period.</Empty>
      )}
    </>
  );
}
