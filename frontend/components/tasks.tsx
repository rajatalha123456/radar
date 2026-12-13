"use client";

import { useMutation } from "@tanstack/react-query";
import { Check } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Empty, ErrorText } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { localToIso, type Person, personName, type Task } from "@/lib/accounts";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { usePeople } from "@/lib/people";
import { can } from "@/lib/permissions";
import { cn, formatDateTime } from "@/lib/utils";

/** New task, optionally linked to a record (AM-06). Defaults to the current user. */
export function TaskForm({
  entityType,
  entityId,
  onDone,
}: {
  entityType?: string;
  entityId?: string;
  onDone: () => void;
}) {
  const { data: me } = useMe();
  const people = usePeople();
  const [v, setV] = useState({ title: "", description: "", due_at: "", priority: "normal", assignee_id: "" });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const create = useMutation({
    mutationFn: () =>
      api<Task>("/tasks", {
        method: "POST",
        body: {
          title: v.title,
          description: v.description || null,
          due_at: localToIso(v.due_at),
          priority: v.priority,
          assignee_id: v.assignee_id || me?.id || null,
          entity_type: entityType ?? null,
          entity_id: entityId ?? null,
        },
      }),
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <Field label="Task">
        <Input required minLength={2} value={v.title} onChange={(e) => set({ title: e.target.value })} dir="auto" />
      </Field>
      <div className="grid gap-4 md:grid-cols-3">
        <Field label="Due">
          <Input type="datetime-local" value={v.due_at} onChange={(e) => set({ due_at: e.target.value })} />
        </Field>
        <Field label="Priority">
          <Select value={v.priority} onChange={(e) => set({ priority: e.target.value })}>
            <option value="low">Low</option>
            <option value="normal">Normal</option>
            <option value="high">High</option>
          </Select>
        </Field>
        <Field label="Assignee">
          <Select value={v.assignee_id} onChange={(e) => set({ assignee_id: e.target.value })}>
            <option value="">Me</option>
            {people.data
              ?.filter((p) => p.id !== me?.id)
              .map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
          </Select>
        </Field>
      </div>
      <Field label="Details">
        <Textarea rows={3} value={v.description} onChange={(e) => set({ description: e.target.value })} />
      </Field>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Add task
        </Button>
      </div>
    </form>
  );
}

/** Task rows with a "Done" button for the assignee or an Account Map writer (D-87). */
export function TaskList({
  tasks,
  people,
  onChanged,
  showLink = false,
}: {
  tasks: Task[];
  people: Person[];
  onChanged: () => void;
  showLink?: boolean;
}) {
  const { data: me } = useMe();
  const done = useMutation({
    mutationFn: (id: string) => api(`/tasks/${id}`, { method: "PATCH", body: { status: "done" } }),
    onSuccess: onChanged,
  });
  if (!tasks.length) return <Empty>No open tasks.</Empty>;
  return (
    <>
      <ErrorText error={done.error} />
      <ul className="grid gap-2 text-sm">
        {tasks.map((t) => {
          const mayEdit = t.assignee_id === me?.id || can(me, "accounts", "W");
          return (
            <li
              key={t.id}
              data-testid="task-row"
              className={cn("flex items-start justify-between gap-3 rounded-md p-2", t.overdue && t.status === "open" ? "bg-destructive/10" : "")}
            >
              <div className="min-w-0">
                <p className={cn("font-medium", t.status === "done" ? "line-through opacity-60" : "")} dir="auto">
                  {t.title}
                </p>
                <p className="text-xs text-muted-foreground">
                  {t.due_at ? `Due ${formatDateTime(t.due_at)}` : "No due date"} · {personName(t.assignee_id, people)}
                  {t.priority === "high" ? " · high priority" : ""}
                </p>
                {showLink && t.entity_link ? (
                  <Link href={t.entity_link} className="text-xs text-primary hover:underline" dir="auto">
                    {t.entity_label ?? "Linked record"}
                  </Link>
                ) : null}
              </div>
              <div className="flex shrink-0 items-center gap-2">
                {t.overdue && t.status === "open" ? <Badge variant="destructive">Overdue</Badge> : null}
                {t.status === "open" && mayEdit ? (
                  <Button size="sm" variant="outline" onClick={() => done.mutate(t.id)} disabled={done.isPending} aria-label={`Mark done: ${t.title}`}>
                    <Check /> Done
                  </Button>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}
