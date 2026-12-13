"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { formatDate } from "@/lib/utils";

type Usage = {
  provider: string;
  model: string;
  date: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  errors_429: number;
  failures: number;
};
type LimitRow = {
  provider: string;
  model: string;
  limits: { rpm: number; tpm: number; rpd: number };
  enforced: { rpm: number; tpm: number; rpd: number };
  used_today: number;
};
type RunResult = {
  status: string;
  output: Record<string, unknown> | null;
  provider: string | null;
  model: string | null;
  cached: boolean;
  retry_at: string | null;
  errors: string[];
};

function TestRun() {
  const [title, setTitle] = useState("Supply, installation and commissioning of AML transaction monitoring software");
  const [agency, setAgency] = useState("A public sector bank");
  const [text, setText] = useState("Bidders must integrate with goAML for FMU reporting and provide 3 years of support.");
  const run = useMutation({
    mutationFn: () =>
      api<RunResult>("/ai/run", { method: "POST", body: { task_id: "tender_filter", inputs: { title, agency, text } } }),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Test the AI providers</CardTitle>
        <CardDescription>
          Runs the sample <code>tender_filter</code> task through LLMService (rate limiter, fallback, schema check). Uses one
          request of free quota unless the same input was run before.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        <Field label="Tender title">
          <Input value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field label="Agency">
          <Input value={agency} onChange={(e) => setAgency(e.target.value)} />
        </Field>
        <Field label="Text">
          <Textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <div>
          <Button onClick={() => run.mutate()} disabled={run.isPending}>
            {run.isPending ? "Running…" : "Run test"}
          </Button>
        </div>
        <ErrorText error={run.error} />
        {run.data ? (
          <div className="grid gap-2 rounded-md border border-border p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={run.data.status} />
              <Badge variant="ai">AI</Badge>
              {run.data.provider ? <Badge variant="outline">{`${run.data.provider} · ${run.data.model}`}</Badge> : null}
              {run.data.cached ? <Badge variant="secondary">from cache</Badge> : null}
            </div>
            {run.data.output ? (
              <pre className="overflow-x-auto rounded bg-muted p-2 text-xs">{JSON.stringify(run.data.output, null, 2)}</pre>
            ) : null}
            {run.data.retry_at ? <p>Waiting for AI quota until {run.data.retry_at}</p> : null}
            {run.data.errors.length ? (
              <p className="text-xs text-muted-foreground">Attempts: {run.data.errors.join("; ")}</p>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

// AI usage per provider (Section 7, rule 11). Free tiers only: no billing account is linked.
export default function AIPage() {
  const { data: me } = useMe();
  const usage = useQuery({ queryKey: ["ai", "usage"], queryFn: () => api<Usage[]>("/ai/usage") });
  const limits = useQuery({ queryKey: ["ai", "limits"], queryFn: () => api<LimitRow[]>("/ai/limits"), refetchInterval: 30_000 });

  return (
    <>
      <PageHeader
        title="AI usage"
        description="Free-tier quotas. The limiter stops at 80% of each limit; jobs then wait for the daily reset (midnight Pacific time)."
      />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Today</CardTitle>
          </CardHeader>
          <CardContent>
            {limits.isLoading ? (
              <Loading />
            ) : (
              <Table>
                <THead>
                  <TR>
                    <TH>Provider · model</TH>
                    <TH>Requests today</TH>
                    <TH>Per minute</TH>
                  </TR>
                </THead>
                <TBody>
                  {limits.data?.map((l) => {
                    const pct = Math.round((l.used_today / l.enforced.rpd) * 100);
                    return (
                      <TR key={`${l.provider}:${l.model}`}>
                        <TD className="text-xs">
                          <span className="font-medium">{l.provider}</span> · {l.model}
                        </TD>
                        <TD>
                          <div className="flex items-center gap-2">
                            <div className="h-2 w-24 overflow-hidden rounded bg-muted">
                              <div
                                className={pct >= 80 ? "h-full bg-warning" : "h-full bg-primary"}
                                style={{ width: `${Math.min(100, pct)}%` }}
                              />
                            </div>
                            <span className="text-xs">
                              {l.used_today}/{l.enforced.rpd}
                            </span>
                          </div>
                        </TD>
                        <TD className="text-xs">{l.enforced.rpm} req</TD>
                      </TR>
                    );
                  })}
                </TBody>
              </Table>
            )}
          </CardContent>
        </Card>
        {can(me, "settings", "W") ? <TestRun /> : null}
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Daily history</CardTitle>
          </CardHeader>
          <CardContent>
            {usage.isLoading ? (
              <Loading />
            ) : usage.data?.length ? (
              <Table>
                <THead>
                  <TR>
                    <TH>Date</TH>
                    <TH>Provider · model</TH>
                    <TH>Requests</TH>
                    <TH>Input tokens</TH>
                    <TH>Output tokens</TH>
                    <TH>429s</TH>
                    <TH>Failures</TH>
                  </TR>
                </THead>
                <TBody>
                  {usage.data.map((u) => (
                    <TR key={`${u.date}-${u.provider}-${u.model}`}>
                      <TD>{formatDate(u.date)}</TD>
                      <TD className="text-xs">
                        {u.provider} · {u.model}
                      </TD>
                      <TD>{u.requests}</TD>
                      <TD>{u.input_tokens.toLocaleString()}</TD>
                      <TD>{u.output_tokens.toLocaleString()}</TD>
                      <TD>{u.errors_429}</TD>
                      <TD>{u.failures}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            ) : (
              <Empty>No AI calls yet.</Empty>
            )}
            <ErrorText error={usage.error} />
          </CardContent>
        </Card>
      </div>
    </>
  );
}
