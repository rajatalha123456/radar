"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";

import { ExportButton } from "@/components/export-button";
import { TaskForm, TaskList } from "@/components/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/input";
import type { Task } from "@/lib/accounts";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { usePeople } from "@/lib/people";
import { can } from "@/lib/permissions";

// Tasks (AM-06): mine or everyone's, open or done, with the overdue ones highlighted.
export default function TasksPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const people = usePeople();
  const seeAll = can(me, "accounts", "R");
  const canCreate = can(me, "accounts", "W");
  const [f, setF] = useState({ scope: "mine", status: "open", overdue: false, q: "", assignee_id: "" });
  const [adding, setAdding] = useState(false);
  const tasks = useQuery({
    queryKey: ["tasks", f],
    queryFn: () =>
      api<Page<Task>>("/tasks", {
        query: {
          mine: f.scope === "mine",
          status: f.status,
          overdue: f.overdue || undefined,
          q: f.q,
          assignee_id: f.scope === "all" ? f.assignee_id : "",
          page_size: 100,
        },
      }),
    placeholderData: (prev) => prev,
  });
  const set = (patch: Partial<typeof f>) => setF({ ...f, ...patch });
  const refresh = () => {
    setAdding(false);
    qc.invalidateQueries({ queryKey: ["tasks"] });
  };
  return (
    <>
      <PageHeader
        title="Tasks"
        description="Follow-ups for accounts, opportunities, tenders and regulatory items."
        actions={
          <>
            <ExportButton entity="tasks" query={{ q: f.q, status: f.status }} />
            {canCreate ? (
            <Button onClick={() => setAdding(true)}>
              <Plus /> Add task
            </Button>
          ) : null}
          </>
        }
      />
      <Card className="mb-4">
        <CardContent className="grid gap-3 pt-5 md:grid-cols-5">
          {seeAll ? (
            <Select value={f.scope} onChange={(e) => set({ scope: e.target.value })} aria-label="Whose tasks">
              <option value="mine">My tasks</option>
              <option value="all">Everyone&apos;s tasks</option>
            </Select>
          ) : null}
          {seeAll && f.scope === "all" ? (
            <Select value={f.assignee_id} onChange={(e) => set({ assignee_id: e.target.value })} aria-label="Assignee">
              <option value="">Any assignee</option>
              {people.data?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          ) : null}
          <Select value={f.status} onChange={(e) => set({ status: e.target.value })} aria-label="Status">
            <option value="open">Open</option>
            <option value="done">Done</option>
            <option value="cancelled">Cancelled</option>
            <option value="">Any status</option>
          </Select>
          <Input value={f.q} onChange={(e) => set({ q: e.target.value })} placeholder="Search tasks…" aria-label="Search tasks" dir="auto" />
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={f.overdue} onChange={(e) => set({ overdue: e.target.checked })} />
            Overdue only
          </label>
        </CardContent>
      </Card>
      <ErrorText error={tasks.error} />
      <Card>
        <CardContent className="pt-5">
          {tasks.isLoading ? (
            <Loading />
          ) : (
            <TaskList tasks={tasks.data?.items ?? []} people={people.data ?? []} onChanged={refresh} showLink />
          )}
        </CardContent>
      </Card>
      <Dialog open={adding} onClose={() => setAdding(false)} title="Add a task" className="max-w-2xl">
        {adding ? <TaskForm onDone={refresh} /> : null}
      </Dialog>
    </>
  );
}
