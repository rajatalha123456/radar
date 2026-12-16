"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatElapsed, USAGE_METRICS, type UsageMetric, type UsageReport } from "@/lib/pilot";
import { roleLabel } from "@/lib/permissions";
import { formatDate } from "@/lib/utils";

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-md border border-border p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold">{value}</p>
      {hint ? <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p> : null}
    </div>
  );
}

// Pilot usage (ENG-04): per user and week, the figures the pilot report needs.
export default function UsagePage() {
  const [weeks, setWeeks] = useState("6");
  const [metric, setMetric] = useState<UsageMetric>("logins");
  const report = useQuery({
    queryKey: ["reports", "usage", weeks],
    queryFn: () => api<UsageReport>("/reports/usage", { query: { weeks } }),
  });
  const data = report.data;
  const stl = data?.speed_to_lead;
  const label = USAGE_METRICS.find((m) => m.key === metric)?.label ?? "";
  return (
    <>
      <PageHeader
        title="Pilot usage"
        description="Who uses the system, week by week (Monday to Sunday, Pakistan time). Active days is the pilot exit figure: 4 of 5 working days."
      />
      <div className="mb-4 flex flex-wrap gap-2">
        <Select value={weeks} onChange={(e) => setWeeks(e.target.value)} aria-label="Weeks" className="w-40">
          {[2, 4, 6, 8, 12].map((n) => (
            <option key={n} value={n}>
              Last {n} weeks
            </option>
          ))}
        </Select>
        <Select value={metric} onChange={(e) => setMetric(e.target.value as UsageMetric)} aria-label="Figure by week" className="w-56">
          {USAGE_METRICS.map((m) => (
            <option key={m.key} value={m.key}>
              Weekly: {m.label}
            </option>
          ))}
        </Select>
      </div>
      <ErrorText error={report.error} />
      {report.isLoading ? <Loading /> : null}
      {stl ? (
        <Card className="mb-4">
          <CardHeader>
            <CardTitle>Speed to lead</CardTitle>
            <CardDescription>From the First contact made button on the Inquiries screen.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 md:grid-cols-4">
            <Stat label="Inquiries" value={String(stl.inquiries)} />
            <Stat label="Contacted" value={`${stl.contacted} of ${stl.inquiries}`} />
            <Stat label="Median time to contact" value={stl.median_minutes === null ? "—" : formatElapsed(stl.median_minutes)} />
            <Stat label="Contacted within 1 hour" value={String(stl.within_hour)} />
          </CardContent>
        </Card>
      ) : null}
      {data ? (
        <Card className="mb-4">
          <CardHeader>
            <CardTitle>{label} per week</CardTitle>
          </CardHeader>
          <CardContent>
            {data.users.length ? (
              <Table>
                <THead>
                  <TR className="hover:bg-transparent">
                    <TH>User</TH>
                    {data.weeks.map((w) => (
                      <TH key={w} className="text-right">
                        {formatDate(w)}
                      </TH>
                    ))}
                    <TH className="text-right">Total</TH>
                  </TR>
                </THead>
                <TBody>
                  {data.users.map((u) => (
                    <TR key={u.user_id} data-testid="usage-user">
                      <TD>
                        <span className="font-medium">{u.name}</span>{" "}
                        {u.is_active ? null : <Badge variant="outline">Inactive</Badge>}
                        <p className="text-xs text-muted-foreground">{u.roles.map(roleLabel).join(", ") || "No role"}</p>
                      </TD>
                      {u.weeks.map((w) => (
                        <TD key={w.week} className="text-right tabular-nums">
                          {w[metric]}
                        </TD>
                      ))}
                      <TD className="text-right font-medium tabular-nums">{u.totals[metric]}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            ) : (
              <Empty>No users yet.</Empty>
            )}
          </CardContent>
        </Card>
      ) : null}
      {data ? (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Totals per user</CardTitle>
              <CardDescription>All figures over the weeks shown.</CardDescription>
            </CardHeader>
            <CardContent>
              <Table>
                <THead>
                  <TR className="hover:bg-transparent">
                    <TH>User</TH>
                    {USAGE_METRICS.map((m) => (
                      <TH key={m.key} className="text-right">
                        {m.label}
                      </TH>
                    ))}
                  </TR>
                </THead>
                <TBody>
                  {data.users.map((u) => (
                    <TR key={u.user_id}>
                      <TD>{u.name}</TD>
                      {USAGE_METRICS.map((m) => (
                        <TD key={m.key} className="text-right tabular-nums">
                          {u.totals[m.key]}
                        </TD>
                      ))}
                    </TR>
                  ))}
                </TBody>
              </Table>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Screens used</CardTitle>
              <CardDescription>Which screens the team opens, most used first.</CardDescription>
            </CardHeader>
            <CardContent>
              {data.screens.length ? (
                <Table>
                  <THead>
                    <TR className="hover:bg-transparent">
                      <TH>Screen</TH>
                      <TH className="text-right">Views</TH>
                      <TH className="text-right">Users</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {data.screens.map((s) => (
                      <TR key={s.path}>
                        <TD>
                          <code>{s.path}</code>
                        </TD>
                        <TD className="text-right tabular-nums">{s.views}</TD>
                        <TD className="text-right tabular-nums">{s.users}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              ) : (
                <Empty>No screens opened in this period.</Empty>
              )}
            </CardContent>
          </Card>
        </div>
      ) : null}
    </>
  );
}
