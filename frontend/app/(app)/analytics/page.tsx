"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { type Bar, ChartCard, HBars, StatTile, WeekColumns } from "@/components/charts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";
import {
  byCurrency,
  compactMoney,
  fullMoney,
  label,
  type Overview,
  pct,
  periodFor,
  RANGES,
} from "@/lib/analytics";
import { api } from "@/lib/api";

// Analytics dashboard (AN-01) with CSV export of every chart (AN-03) and a preview of the
// Monday digest (AN-02). Counting rules are in docs/DECISIONS.md (Phase 5).
export default function AnalyticsPage() {
  const [range, setRange] = useState<string>("90");
  const [custom, setCustom] = useState(periodFor(90));
  const period = range === "custom" ? custom : periodFor(RANGES.find((r) => r.key === range)!.days);
  const data = useQuery({
    queryKey: ["analytics", period.start, period.end],
    queryFn: () => api<Overview>("/analytics/overview", { query: period }),
  });
  const o = data.data;

  return (
    <>
      <PageHeader
        title="Analytics"
        description="Tenders, pipeline, proposals, regulatory items and outreach for the chosen period (Pakistan time)."
      />
      <div className="mb-5 flex flex-wrap items-end gap-2" role="group" aria-label="Period">
        {RANGES.map((r) => (
          <Button
            key={r.key}
            size="sm"
            variant={range === r.key ? "default" : "outline"}
            onClick={() => setRange(r.key)}
            aria-pressed={range === r.key}
          >
            {r.label}
          </Button>
        ))}
        <Button
          size="sm"
          variant={range === "custom" ? "default" : "outline"}
          onClick={() => setRange("custom")}
          aria-pressed={range === "custom"}
        >
          Custom
        </Button>
        {range === "custom" ? (
          <>
            <label className="text-sm">
              <span className="sr-only">From</span>
              <Input
                type="date"
                value={custom.start}
                max={custom.end}
                onChange={(e) => e.target.value && setCustom({ ...custom, start: e.target.value })}
                aria-label="From"
              />
            </label>
            <label className="text-sm">
              <span className="sr-only">To</span>
              <Input
                type="date"
                value={custom.end}
                min={custom.start}
                onChange={(e) => e.target.value && setCustom({ ...custom, end: e.target.value })}
                aria-label="To"
              />
            </label>
          </>
        ) : null}
        {o ? (
          <span className="ml-auto text-xs text-muted-foreground" data-testid="analytics-period">
            {o.period.start} to {o.period.end}
          </span>
        ) : null}
      </div>

      <ErrorText error={data.error} />
      {data.isLoading ? <Loading /> : null}
      {o ? <Dashboard o={o} period={period} /> : null}
      <DigestPreview />
    </>
  );
}

function Dashboard({ o, period }: { o: Overview; period: { start: string; end: string } }) {
  const t = o.tenders;
  const p = o.pipeline;
  const pr = o.proposals;
  const rg = o.regulatory;
  const ou = o.outreach;
  const high = rg.by_score.find((b) => b.band === "high")?.count ?? 0;

  const funnel: Bar[] = [
    { key: "found", label: "Found", value: t.found },
    { key: "relevant", label: `Relevant (score ${t.relevant_threshold}+)`, value: t.relevant },
    { key: "submitted", label: "Submitted", value: t.submitted },
    { key: "won", label: "Won", value: t.won },
  ];
  const outreachBars: Bar[] = [
    { key: "sent", label: "Sent", value: ou.sent },
    { key: "simulated", label: "Simulated (not sent)", value: ou.simulated },
    { key: "replies", label: "Replies", value: ou.replies, detail: `Reply rate ${pct(ou.reply_rate)}` },
    { key: "interested", label: "Interested", value: ou.interested },
    { key: "booked", label: "Demos booked", value: ou.demos.booked },
    { key: "held", label: "Demos held", value: ou.demos.held },
    { key: "converted", label: "Converted", value: ou.demos.converted },
  ];

  return (
    <div className="space-y-5">
      <section aria-label="Key figures" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile
          testId="tile-tenders"
          label="Tenders found"
          value={t.found}
          hint={`${t.relevant} relevant · ${t.submitted} submitted`}
        />
        <StatTile testId="tile-won" label="Tenders won" value={t.won} hint={`Win rate ${pct(t.win_rate)} (won / decided)`} />
        <StatTile
          testId="tile-pipeline"
          label="Open pipeline"
          value={p.open_value.length ? p.open_value.map(compactMoney).join(" · ") : "0"}
          hint={`${p.open_count} open opportunities`}
        />
        <StatTile
          testId="tile-proposals"
          label="Proposals on time"
          value={pct(pr.on_time_rate)}
          hint={`${pr.on_time} on time, ${pr.late} late · ${pr.overdue_now} overdue now`}
        />
        <StatTile testId="tile-regulatory" label="Regulatory items" value={rg.total} hint={`${high} scored 70+`} />
        <StatTile
          testId="tile-outreach"
          label="Outreach"
          value={ou.sent + ou.simulated}
          hint={ou.simulated ? `${ou.sent} sent, ${ou.simulated} simulated` : `${ou.sent} sent`}
        />
        <StatTile testId="tile-replies" label="Replies" value={ou.replies} hint={`${ou.interested} interested`} />
        <StatTile
          testId="tile-demos"
          label="Demos"
          value={ou.demos.booked}
          hint={`${ou.demos.held} held · ${ou.demos.converted} converted`}
        />
      </section>

      <ChartCard
        title="Tenders per week"
        description="Found, and relevant (IT-related, scored at or above the digest threshold)."
        exportEntity="analytics_tenders_by_week"
        query={period}
        table={{
          columns: ["Week of", "Found", "Relevant"],
          rows: t.by_week.map((w) => [w.week, w.found, w.relevant]),
        }}
      >
        <WeekColumns points={t.by_week} />
      </ChartCard>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <ChartCard
          title="Tender funnel"
          description="Tenders found in the period and how far they got."
          exportEntity="analytics_tenders_by_stage"
          query={period}
          table={{ columns: ["Step", "Tenders"], rows: funnel.map((b) => [b.label, b.value]) }}
        >
          <HBars bars={funnel} />
        </ChartCard>
        <ChartCard
          title="Tenders by source"
          exportEntity="analytics_tenders_by_source"
          query={period}
          table={{
            columns: ["Source", "Found", "Relevant"],
            rows: t.by_source.map((s) => [s.source, s.found, s.relevant]),
          }}
        >
          <HBars
            bars={t.by_source.slice(0, 12).map((s) => ({
              key: s.source,
              label: s.source,
              value: s.found,
              detail: `${s.relevant} relevant`,
            }))}
          />
        </ChartCard>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <MoneyChart
          title="Pipeline value by stage"
          description="Open opportunities now. PKR and USD are shown apart (no exchange rate)."
          exportEntity="analytics_pipeline_by_stage"
          period={period}
          rows={p.by_stage.map((r) => ({ key: r.stage, ...r }))}
        />
        <MoneyChart
          title="Pipeline value by source"
          description="Where the open opportunities came from."
          exportEntity="analytics_pipeline_by_source"
          period={period}
          rows={p.by_source.map((r) => ({ key: r.source, ...r }))}
        />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <ChartCard
          title="Regulatory items by score"
          description="Items found in the period, by opportunity score."
          exportEntity="analytics_regulatory_by_score"
          query={period}
          table={{ columns: ["Score", "Items"], rows: rg.by_score.map((b) => [bandLabel(b.band), b.count]) }}
        >
          <HBars bars={rg.by_score.map((b) => ({ key: b.band, label: bandLabel(b.band), value: b.count }))} />
        </ChartCard>
        <ChartCard
          title="Regulatory items by regulator"
          exportEntity="analytics_regulatory_by_regulator"
          query={period}
          table={{
            columns: ["Regulator", "Items", "Scored 70+"],
            rows: rg.by_regulator.map((r) => [r.regulator, r.count, r.high]),
          }}
        >
          <HBars
            bars={rg.by_regulator.slice(0, 12).map((r) => ({
              key: r.regulator,
              label: r.regulator,
              value: r.count,
              detail: `${r.high} scored 70+`,
            }))}
          />
        </ChartCard>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <ChartCard
          title="Outreach"
          description={
            ou.simulated
              ? "Simulated messages were not e-mailed (OUTREACH_SENDING_ENABLED=false)."
              : "Product Lane messages, replies and demos in the period."
          }
          table={{ columns: ["Step", "Count"], rows: outreachBars.map((b) => [b.label, b.value]) }}
        >
          <HBars bars={outreachBars} empty="No outreach in this period." />
        </ChartCard>
        <ChartCard
          title="Replies by category"
          exportEntity="analytics_outreach_by_category"
          query={period}
          table={{
            columns: ["Category", "Replies"],
            rows: ou.replies_by_category.map((c) => [label(c.category), c.count]),
          }}
        >
          <HBars
            bars={ou.replies_by_category.map((c) => ({ key: c.category, label: label(c.category), value: c.count }))}
            empty="No replies in this period."
          />
        </ChartCard>
      </div>

      <p className="text-xs text-muted-foreground">
        Generated {new Date(o.generated_at).toLocaleString("en-GB", { timeZone: "Asia/Karachi" })} (Pakistan time).
        Opportunities won in the period: {p.won} · lost: {p.lost} · win rate {pct(p.win_rate)}
        {p.won_value.length ? ` · won value ${p.won_value.map((m) => fullMoney(m.currency, m.value)).join(", ")}` : ""}.
      </p>
    </div>
  );
}

function bandLabel(band: string): string {
  return { high: "70-100", medium: "40-69", low: "0-39", unscored: "Not scored" }[band] ?? band;
}

type MoneyRow = { key: string; currency: string; count: number; value: string };

function MoneyChart({
  title,
  description,
  exportEntity,
  period,
  rows,
}: {
  title: string;
  description: string;
  exportEntity: string;
  period: { start: string; end: string };
  rows: MoneyRow[];
}) {
  const groups = byCurrency(rows);
  const currencies = Object.keys(groups).sort();
  return (
    <ChartCard
      title={title}
      description={description}
      exportEntity={exportEntity}
      query={period}
      table={{
        columns: ["", "Currency", "Opportunities", "Value"],
        rows: rows.map((r) => [label(r.key), r.currency, r.count, fullMoney(r.currency, r.value)]),
      }}
    >
      {currencies.length ? (
        <div className="space-y-4">
          {currencies.map((c) => (
            <div key={c}>
              {currencies.length > 1 ? <p className="mb-1 text-xs font-medium text-muted-foreground">{c}</p> : null}
              <HBars
                bars={(groups[c] ?? []).map((r) => ({
                  key: `${r.key}-${c}`,
                  label: label(r.key),
                  value: Number(r.value),
                  display: compactMoney({ currency: c, value: r.value }),
                  detail: `${r.count} opportunit${r.count === 1 ? "y" : "ies"} · ${fullMoney(c, r.value)}`,
                }))}
                empty="Open opportunities have no value yet."
              />
            </div>
          ))}
        </div>
      ) : (
        <HBars bars={[]} empty="No open opportunities." />
      )}
    </ChartCard>
  );
}

function DigestPreview() {
  const [open, setOpen] = useState(false);
  const preview = useQuery({
    queryKey: ["analytics", "digest-preview"],
    queryFn: () => api<{ title: string; body: string }>("/analytics/weekly-digest/preview"),
    enabled: open,
  });
  return (
    <Card className="mt-5">
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle className="text-base">Monday digest</CardTitle>
        <Button size="sm" variant="outline" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? "Hide preview" : "Preview"}
        </Button>
      </CardHeader>
      <CardContent>
        <p className="text-sm text-muted-foreground">
          Every Monday at 09:00 Pakistan time, Directors get last week&apos;s numbers, the top new opportunities and the
          deadlines of the next 14 days (in the app and by e-mail).
        </p>
        {open ? (
          <>
            <ErrorText error={preview.error} />
            {preview.isLoading ? <Loading /> : null}
            {preview.data ? (
              <pre
                data-testid="digest-preview"
                dir="auto"
                className="mt-3 max-h-96 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 text-xs"
              >
                {preview.data.title}
                {"\n\n"}
                {preview.data.body}
              </pre>
            ) : null}
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
