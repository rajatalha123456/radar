"use client";

import { useState } from "react";

import { ExportButton } from "@/components/export-button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { barWidth } from "@/lib/analytics";
import type { Query } from "@/lib/api";
import { cn } from "@/lib/utils";

// Small, dependency-free charts for the Analytics screen (AN-01). Every chart has a table
// view and a CSV download (AN-03); values are direct labels, so colour never carries meaning
// alone. Text uses text colours; only the marks use the series colours.

export type TableSpec = { columns: string[]; rows: (string | number)[][] };

export function ChartCard({
  title,
  description,
  exportEntity,
  query,
  table,
  children,
  className,
}: {
  title: string;
  description?: string;
  exportEntity?: string;
  query?: Query;
  table: TableSpec;
  children: React.ReactNode;
  className?: string;
}) {
  const [asTable, setAsTable] = useState(false);
  const slug = title.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  return (
    <Card className={className} data-testid={`chart-${slug}`}>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div className="space-y-1">
          <CardTitle className="text-base">{title}</CardTitle>
          {description ? <CardDescription>{description}</CardDescription> : null}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={() => setAsTable((v) => !v)}
            className="h-9 rounded-md border border-border px-3 text-sm hover:bg-muted"
            aria-pressed={asTable}
          >
            {asTable ? "Chart" : "Table"}
          </button>
          {exportEntity ? <ExportButton entity={exportEntity} query={query} label="CSV" /> : null}
        </div>
      </CardHeader>
      <CardContent>{asTable ? <DataTable table={table} /> : children}</CardContent>
    </Card>
  );
}

export function DataTable({ table }: { table: TableSpec }) {
  if (!table.rows.length) return <NoData />;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground">
            {table.columns.map((c, i) => (
              <th key={c} className={cn("py-2 pr-3 font-medium", i > 0 && "text-right")}>
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r} className="border-b border-border last:border-0">
              {row.map((cell, i) => (
                <td key={i} className={cn("py-1.5 pr-3", i > 0 && "text-right tabular-nums")}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function NoData({ children = "No data for this period." }: { children?: React.ReactNode }) {
  return <p className="py-6 text-center text-sm text-muted-foreground">{children}</p>;
}

export type Bar = { key: string; label: string; value: number; display?: string; detail?: string };

/** One series of horizontal bars: label, bar, value. Hover shows the detail line. */
export function HBars({ bars, empty }: { bars: Bar[]; empty?: string }) {
  const [hover, setHover] = useState<string | null>(null);
  const max = Math.max(0, ...bars.map((b) => b.value));
  if (!bars.length || max === 0) return <NoData>{empty}</NoData>;
  return (
    <ul className="space-y-1" onMouseLeave={() => setHover(null)}>
      {bars.map((b) => (
        <li
          key={b.key}
          className={cn(
            "relative grid grid-cols-[minmax(6rem,11rem)_1fr_auto] items-center gap-3 rounded px-1 py-1",
            hover === b.key && "bg-muted",
          )}
          onMouseEnter={() => setHover(b.key)}
          data-testid="bar-row"
        >
          <span className="truncate text-sm" title={b.label}>
            {b.label}
          </span>
          <span className="h-3 w-full">
            <span
              className="block h-3 rounded-r-[4px] bg-series-1"
              style={{ width: `${barWidth(b.value, max)}%` }}
            />
          </span>
          <span className="min-w-12 text-right text-sm tabular-nums">{b.display ?? b.value}</span>
          {hover === b.key && b.detail ? (
            <span
              role="tooltip"
              className="pointer-events-none absolute right-0 top-full z-10 mt-1 rounded-md border border-border bg-card px-2 py-1 text-xs shadow-md"
            >
              {b.detail}
            </span>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

export type WeekPoint = { week: string; found: number; relevant: number };

/** Weekly found vs relevant tenders: paired columns on one axis, legend, hover tooltip. */
export function WeekColumns({ points }: { points: WeekPoint[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(0, ...points.map((p) => p.found));
  if (!points.length || max === 0) return <NoData />;
  const labelEvery = Math.ceil(points.length / 8);
  const fmt = (w: string) =>
    new Date(`${w}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  const active = hover === null ? null : points[hover];
  return (
    <div>
      <div className="mb-2 flex items-center gap-4 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm bg-series-1" /> Found
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm bg-series-2" /> Relevant
        </span>
        <span className="ml-auto tabular-nums">max {max} / week</span>
      </div>
      <div className="relative">
        <div
          className="flex h-40 items-end gap-[2px] border-b border-border"
          onMouseLeave={() => setHover(null)}
          role="img"
          aria-label="Tenders found and relevant per week"
        >
          {points.map((p, i) => (
            <div
              key={p.week}
              className={cn("flex h-full flex-1 items-end justify-center gap-[2px] rounded-t", hover === i && "bg-muted")}
              onMouseEnter={() => setHover(i)}
              data-testid="week-column"
            >
              <span
                className="w-full max-w-3 rounded-t-[4px] bg-series-1"
                style={{ height: `${barWidth(p.found, max)}%` }}
              />
              <span
                className="w-full max-w-3 rounded-t-[4px] bg-series-2"
                style={{ height: `${barWidth(p.relevant, max)}%` }}
              />
            </div>
          ))}
        </div>
        {active ? (
          <div
            role="tooltip"
            className="pointer-events-none absolute top-0 z-10 rounded-md border border-border bg-card px-2 py-1 text-xs shadow-md"
            style={{ left: `min(calc(${((hover ?? 0) / points.length) * 100}% + 8px), calc(100% - 9rem))` }}
          >
            <div className="font-medium">Week of {fmt(active.week)}</div>
            <div>Found: {active.found}</div>
            <div>Relevant: {active.relevant}</div>
          </div>
        ) : null}
      </div>
      <div className="mt-1 flex gap-[2px] text-[11px] text-muted-foreground">
        {points.map((p, i) => (
          <span key={p.week} className="flex-1 text-center">
            {i % labelEvery === 0 ? fmt(p.week) : ""}
          </span>
        ))}
      </div>
    </div>
  );
}

export function StatTile({
  label,
  value,
  hint,
  testId,
}: {
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  testId?: string;
}) {
  return (
    <Card data-testid={testId}>
      <CardContent className="p-4">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
        <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
        {hint ? <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p> : null}
      </CardContent>
    </Card>
  );
}
