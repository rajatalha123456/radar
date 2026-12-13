"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import {
  formatLatency,
  formatPercent,
  formatValue,
  humanize,
  type TenderQualityReport,
} from "@/lib/tenders";
import { formatDateTime } from "@/lib/utils";

function Stat({ label, value, hint, good }: { label: string; value: string; hint?: string; good?: boolean | null }) {
  return (
    <div className="rounded-md border border-border p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className={`mt-1 text-2xl font-semibold ${good === true ? "text-success" : good === false ? "text-destructive" : ""}`}>
        {value}
      </p>
      {hint ? <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p> : null}
    </div>
  );
}

// Tender AI quality (Phase 1 acceptance): field accuracy from saved corrections, alert latency.
export default function TenderQualityPage() {
  const [limit, setLimit] = useState("50");
  const report = useQuery({
    queryKey: ["reports", "tender-quality", limit],
    queryFn: () => api<TenderQualityReport>("/reports/tender-quality", { query: { limit } }),
  });
  const ex = report.data?.extraction;
  const al = report.data?.alerts;
  const meets = (v: number | null | undefined, target: number) => (v === null || v === undefined ? null : v >= target);

  return (
    <>
      <PageHeader
        title="Tender AI quality"
        description="How often people correct AI-extracted fields, and how quickly high-score tenders are alerted."
        actions={
          <Select value={limit} onChange={(e) => setLimit(e.target.value)} aria-label="Tenders included" className="w-44">
            <option value="20">Last 20 tenders</option>
            <option value="50">Last 50 tenders</option>
            <option value="100">Last 100 tenders</option>
          </Select>
        }
      />
      {report.isLoading ? <Loading /> : null}
      <ErrorText error={report.error} />
      {ex && al ? (
        <div className="grid gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Extraction accuracy</CardTitle>
              <CardDescription>
                Over the last {ex.tenders} tenders the AI extracted. A field counts as wrong when a person corrected it.
                Values nobody checked count as right, so the figure for reviewed tenders (with an owner, a correction or a
                stage past New) is the one to trust. Target {formatPercent(ex.target)}.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <div className="grid gap-3 sm:grid-cols-3">
                <Stat
                  label="Accuracy, reviewed tenders"
                  value={formatPercent(ex.overall.accuracy_reviewed)}
                  hint={`${ex.overall.corrected_reviewed} of ${ex.overall.filled_reviewed} values corrected · ${ex.reviewed} tenders`}
                  good={meets(ex.overall.accuracy_reviewed, ex.target)}
                />
                <Stat
                  label="Accuracy, all extracted tenders"
                  value={formatPercent(ex.overall.accuracy)}
                  hint={`${ex.overall.corrected} of ${ex.overall.filled} values corrected · ${ex.tenders} tenders`}
                />
                <Stat label="Tenders reviewed" value={`${ex.reviewed} / ${ex.tenders}`} />
              </div>
              {ex.fields.length === 0 ? (
                <Empty>No AI-extracted tenders yet.</Empty>
              ) : (
                <Table aria-label="Accuracy per field">
                  <THead>
                    <TR className="hover:bg-transparent">
                      <TH>Field</TH>
                      <TH>AI filled</TH>
                      <TH>Corrected</TH>
                      <TH>Accuracy</TH>
                      <TH>Reviewed: filled / corrected</TH>
                      <TH>Accuracy, reviewed</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {ex.fields.map((f) => (
                      <TR key={f.field}>
                        <TD className="font-medium">{humanize(f.field)}</TD>
                        <TD>{f.filled}</TD>
                        <TD>{f.corrected}</TD>
                        <TD>{formatPercent(f.accuracy)}</TD>
                        <TD>
                          {f.filled_reviewed} / {f.corrected_reviewed}
                        </TD>
                        <TD>
                          {f.accuracy_reviewed === null ? (
                            "—"
                          ) : (
                            <Badge variant={f.accuracy_reviewed >= ex.target ? "success" : "destructive"}>
                              {formatPercent(f.accuracy_reviewed)}
                            </Badge>
                          )}
                        </TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              )}
              {ex.recent_corrections.length ? (
                <div>
                  <p className="mb-2 text-sm font-medium">Recent corrections</p>
                  <Table aria-label="Recent corrections">
                    <THead>
                      <TR className="hover:bg-transparent">
                        <TH>Tender</TH>
                        <TH>Field</TH>
                        <TH>AI value</TH>
                        <TH>Corrected to</TH>
                      </TR>
                    </THead>
                    <TBody>
                      {ex.recent_corrections.map((c, i) => (
                        <TR key={`${c.tender_id}-${c.field}-${i}`}>
                          <TD className="max-w-xs truncate">
                            <Link href={`/tenders/${c.tender_id}`} className="hover:underline" dir="auto">
                              {c.title}
                            </Link>
                          </TD>
                          <TD>{humanize(c.field)}</TD>
                          <TD className="max-w-xs truncate text-muted-foreground" dir="auto">
                            {formatValue(c.ai_value)}
                          </TD>
                          <TD className="max-w-xs truncate" dir="auto">
                            {formatValue(c.corrected_value)}
                          </TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Alert latency</CardTitle>
              <CardDescription>
                The last {al.count} alerted tenders (sample tenders excluded). Measured from when the crawler found the
                tender, and from the portal&apos;s publication time. Most portals publish only a date, which counts as
                00:00, so &quot;from published&quot; is an upper bound. Target: within {formatLatency(al.target_seconds)}.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <div className="grid gap-3 sm:grid-cols-4">
                <Stat
                  label="Within target (from found)"
                  value={al.count ? `${al.within_target} / ${al.count}` : "—"}
                  good={al.count ? al.within_target === al.count : null}
                />
                <Stat label="Median, from found" value={formatLatency(al.crawl_to_alert.median)} />
                <Stat label="90th percentile, from found" value={formatLatency(al.crawl_to_alert.p90)} />
                <Stat label="Median, from published" value={formatLatency(al.published_to_alert.median)} />
              </div>
              {al.items.length === 0 ? (
                <Empty>No tender has been alerted yet.</Empty>
              ) : (
                <Table aria-label="Alerted tenders">
                  <THead>
                    <TR className="hover:bg-transparent">
                      <TH>Tender</TH>
                      <TH>Published</TH>
                      <TH>Found</TH>
                      <TH>Alert sent</TH>
                      <TH>From found</TH>
                      <TH>From published</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {al.items.map((i) => (
                      <TR key={i.tender_id}>
                        <TD className="max-w-xs truncate">
                          <Link href={`/tenders/${i.tender_id}`} className="hover:underline" dir="auto">
                            {i.title}
                          </Link>
                        </TD>
                        <TD className="whitespace-nowrap text-xs">
                          {formatDateTime(i.published_at)}
                          {i.published_date_only ? <span className="text-muted-foreground"> (date only)</span> : null}
                        </TD>
                        <TD className="whitespace-nowrap text-xs">{formatDateTime(i.crawled_at)}</TD>
                        <TD className="whitespace-nowrap text-xs">{formatDateTime(i.alerted_at)}</TD>
                        <TD>
                          <Badge variant={i.crawl_to_alert_seconds <= al.target_seconds ? "success" : "destructive"}>
                            {formatLatency(i.crawl_to_alert_seconds)}
                          </Badge>
                        </TD>
                        <TD className="text-xs">{formatLatency(i.published_to_alert_seconds)}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </div>
      ) : null}
    </>
  );
}
