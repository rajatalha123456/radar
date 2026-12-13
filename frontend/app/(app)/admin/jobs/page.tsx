"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play, RotateCcw } from "lucide-react";
import { useState } from "react";

import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type Job, type JobRun, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { formatDateTime, formatDuration } from "@/lib/utils";

// Job monitor (CORE-06): scheduled jobs, last run, duration, items, errors, run now / retry.
export default function JobsPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "settings", "W");
  const [filter, setFilter] = useState("");

  const jobs = useQuery({ queryKey: ["jobs"], queryFn: () => api<Job[]>("/jobs"), refetchInterval: 10_000 });
  const runs = useQuery({
    queryKey: ["jobs", "runs", filter],
    queryFn: () => api<Page<JobRun>>("/jobs/runs", { query: { job_name: filter, page_size: 50 } }),
    refetchInterval: 10_000,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["jobs"] });
  const runNow = useMutation({
    mutationFn: (job_name: string) => api<JobRun>("/jobs/run", { method: "POST", body: { job_name } }),
    onSuccess: refresh,
  });
  const retry = useMutation({
    mutationFn: (id: string) => api<JobRun>(`/jobs/${id}/retry`, { method: "POST" }),
    onSuccess: refresh,
  });

  return (
    <>
      <PageHeader title="Job monitor" description="Scheduled and background jobs. Times are Pakistan time." />
      <ErrorText error={runNow.error ?? retry.error} />
      <div className="mb-6 grid gap-4 md:grid-cols-2">
        {jobs.isLoading ? <Loading /> : null}
        {jobs.data?.map((job) => (
          <Card key={job.name}>
            <CardHeader>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <CardTitle className="font-mono text-sm">{job.name}</CardTitle>
                  <CardDescription className="mt-1">{job.description}</CardDescription>
                </div>
                {canWrite ? (
                  <Button size="sm" variant="outline" onClick={() => runNow.mutate(job.name)} disabled={runNow.isPending}>
                    <Play /> Run now
                  </Button>
                ) : null}
              </div>
            </CardHeader>
            <CardContent className="grid grid-cols-2 gap-2 text-sm">
              <span className="text-muted-foreground">Schedule (cron, PKT)</span>
              <span className="font-mono">{job.schedule ?? "manual"}</span>
              <span className="text-muted-foreground">Last run</span>
              <span className="flex items-center gap-2">
                {job.last_run ? (
                  <>
                    <StatusBadge status={job.last_run.status} /> {formatDateTime(job.last_run.started_at ?? job.last_run.created_at)}
                  </>
                ) : (
                  "never"
                )}
              </span>
              <span className="text-muted-foreground">Failed runs</span>
              <span>{job.failed_runs}</span>
            </CardContent>
          </Card>
        ))}
      </div>
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between gap-3">
            <CardTitle>Runs</CardTitle>
            <Select className="max-w-60" value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="">All jobs</option>
              {jobs.data?.map((j) => (
                <option key={j.name} value={j.name}>
                  {j.name}
                </option>
              ))}
            </Select>
          </div>
        </CardHeader>
        <CardContent>
          {runs.isLoading ? (
            <Loading />
          ) : runs.data?.items.length ? (
            <Table>
              <THead>
                <TR>
                  <TH>Job</TH>
                  <TH>Status</TH>
                  <TH>Trigger</TH>
                  <TH>Started</TH>
                  <TH>Duration</TH>
                  <TH>Found / new</TH>
                  <TH>Error</TH>
                  <TH />
                </TR>
              </THead>
              <TBody>
                {runs.data.items.map((run) => (
                  <TR key={run.id}>
                    <TD className="font-mono text-xs">{run.job_name}</TD>
                    <TD>
                      <StatusBadge status={run.status} />
                    </TD>
                    <TD>{run.trigger}</TD>
                    <TD>{formatDateTime(run.started_at)}</TD>
                    <TD>{formatDuration(run.duration_ms)}</TD>
                    <TD>
                      {run.items_found} / {run.items_new}
                    </TD>
                    <TD className="max-w-xs truncate text-xs text-destructive" title={run.error ?? ""}>
                      {run.error ?? ""}
                    </TD>
                    <TD>
                      {canWrite && run.status === "failed" ? (
                        <Button size="sm" variant="ghost" onClick={() => retry.mutate(run.id)}>
                          <RotateCcw /> Retry
                        </Button>
                      ) : null}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          ) : (
            <Empty>No runs yet.</Empty>
          )}
        </CardContent>
      </Card>
    </>
  );
}
