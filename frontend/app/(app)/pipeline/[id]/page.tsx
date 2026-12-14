"use client";

import { aiProblem } from "@/lib/ai-status";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, Download, FileText, Mic, Plus, Send, Sparkles, Undo2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { BriefView, ReplyDraft } from "@/components/assist";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { AIProblemNote, Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { oppStageLabel } from "@/lib/accounts";
import { api } from "@/lib/api";
import {
  aiStepLabel,
  type CallNotes,
  fileUrl,
  formatAmount,
  linesToList,
  linesToTeam,
  linesToTimeline,
  linesToWork,
  listToLines,
  type Meeting,
  type Nda,
  type Proposal,
  type ProposalContent,
  type ProposalVersion,
  slaSummary,
  teamToLines,
  timelineToLines,
  versionActions,
  workToLines,
  type Workspace,
} from "@/lib/assist";
import { cn, formatDateTime } from "@/lib/utils";

const BUSY = ["pending", "running"];

function download(fileId: string) {
  const a = document.createElement("a");
  a.href = fileUrl(fileId);
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function StepBadge({ status }: { status: string }) {
  const s = aiStepLabel(status);
  return <Badge variant={s.variant}>{s.label}</Badge>;
}

// ------------------------------------------------------------------ SLA (AA-08)
function SlaCard({ proposal }: { proposal: Proposal | null }) {
  const s = slaSummary(proposal?.sla);
  return (
    <Card data-testid="sla-timer">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Clock className="size-4" /> Proposal SLA
        </CardTitle>
        <CardDescription>5 business days from the discovery call (weekends and holidays excluded).</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-1 text-sm">
        <p
          className={cn(
            "font-medium",
            s.tone === "bad" && "text-destructive",
            s.tone === "warn" && "text-warning",
            s.tone === "ok" && "text-success",
          )}
        >
          {s.text}
        </p>
        {proposal?.sla?.due_at ? <p className="text-muted-foreground">Due {formatDateTime(proposal.sla.due_at)}</p> : null}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ meetings (AA-05)
function NotesView({ notes }: { notes: CallNotes }) {
  const lists: [string, string[] | undefined][] = [
    ["Pain points", notes.pain_points],
    ["Scope", notes.scope],
    ["Integrations", notes.integrations],
    ["Compliance", notes.compliance_needs],
    ["Budget", notes.budget_signals],
    ["Open questions", notes.open_questions],
    ["Next steps", notes.next_steps],
  ];
  return (
    <div className="grid gap-2 text-sm" data-testid="call-notes">
      <p dir="auto">{notes.summary}</p>
      <div className="grid gap-2 md:grid-cols-2">
        {lists
          .filter(([, items]) => items?.length)
          .map(([label, items]) => (
            <div key={label}>
              <p className="text-xs font-medium text-muted-foreground">{label}</p>
              <ul className="list-disc pl-5">
                {items!.map((i) => (
                  <li key={i} dir="auto">
                    {i}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        {notes.timeline ? (
          <div>
            <p className="text-xs font-medium text-muted-foreground">Timeline</p>
            <p>{notes.timeline}</p>
          </div>
        ) : null}
        {notes.stakeholders?.length ? (
          <div>
            <p className="text-xs font-medium text-muted-foreground">Stakeholders</p>
            <ul className="list-disc pl-5">
              {notes.stakeholders.map((s) => (
                <li key={`${s.name}-${s.role}`}>
                  {s.name}
                  {s.role ? ` — ${s.role}` : ""}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function MeetingItem({ m, canWrite, confidential, refresh }: { m: Meeting; canWrite: boolean; confidential: boolean; refresh: () => void }) {
  const [pasted, setPasted] = useState(m.pasted_notes ?? "");
  const [showTranscript, setShowTranscript] = useState(false);
  const held = useMutation({ mutationFn: () => api<Meeting>(`/meetings/${m.id}/held`, { method: "POST" }), onSuccess: refresh });
  const upload = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api<Meeting>(`/meetings/${m.id}/recording`, { form });
    },
    onSuccess: refresh,
  });
  const notes = useMutation({
    mutationFn: () => api<Meeting>(`/meetings/${m.id}/notes`, { body: { pasted_notes: pasted || null } }),
    onSuccess: refresh,
  });
  return (
    <li className="grid gap-3 rounded-md border border-border p-3" data-testid="meeting">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">{m.type === "discovery" ? "Discovery call" : "Follow-up call"}</span>
        {m.held_at ? (
          <Badge variant="success">Held {formatDateTime(m.held_at)}</Badge>
        ) : (
          <Badge variant="secondary">{m.scheduled_at ? `Planned ${formatDateTime(m.scheduled_at)}` : "Not held yet"}</Badge>
        )}
        {m.attendees.length ? <span className="text-muted-foreground">With {m.attendees.map((a) => a.name).join(", ")}</span> : null}
        {canWrite && !m.held_at ? (
          <Button size="sm" variant="outline" onClick={() => held.mutate()} disabled={held.isPending}>
            <CheckCircle2 /> Mark as held
          </Button>
        ) : null}
      </div>
      {canWrite ? (
        <div className="grid gap-3 md:grid-cols-2">
          <Field
            label="Call recording"
            hint={confidential ? "Confidential account: audio is not sent to the AI. Paste your own notes." : "MP3, M4A, WAV, OGG, MP4… English and Urdu. Transcribed with Whisper."}
          >
            <Input
              type="file"
              accept="audio/*,video/mp4,video/webm"
              disabled={confidential || upload.isPending}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) upload.mutate(f);
              }}
            />
          </Field>
          <Field label="Your notes" hint="Paste rough notes; the AI turns them (and any transcript) into structured notes.">
            <Textarea rows={3} value={pasted} onChange={(e) => setPasted(e.target.value)} />
          </Field>
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted-foreground">Transcript</span>
        <StepBadge status={m.transcript_status} />
        {m.transcript ? (
          <Button size="sm" variant="ghost" onClick={() => setShowTranscript((v) => !v)}>
            {showTranscript ? "Hide" : "Show"}
          </Button>
        ) : null}
        <span className="text-muted-foreground">Notes</span>
        <StepBadge status={m.notes_status} />
        {canWrite ? (
          <Button size="sm" variant="outline" onClick={() => notes.mutate()} disabled={notes.isPending || BUSY.includes(m.notes_status)}>
            <Sparkles /> Make notes
          </Button>
        ) : null}
      </div>
      <ErrorText error={held.error ?? upload.error ?? notes.error} />
      <AIProblemNote status={aiProblem(m.notes_status) ? m.notes_status : m.transcript_status} error={m.ai_error} className="text-xs text-muted-foreground" />
      {showTranscript && m.transcript ? (
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded bg-muted p-2 text-xs" dir="auto" data-testid="transcript">
          {m.transcript}
        </pre>
      ) : null}
      {m.notes ? <NotesView notes={m.notes} /> : null}
    </li>
  );
}

function NewMeeting({ oppId, onDone }: { oppId: string; onDone: () => void }) {
  const [form, setForm] = useState({ type: "discovery", scheduled_at: "", attendees: "" });
  const create = useMutation({
    mutationFn: () =>
      api<Meeting>(`/opportunities/${oppId}/meetings`, {
        body: {
          type: form.type,
          scheduled_at: form.scheduled_at ? new Date(form.scheduled_at).toISOString() : null,
          attendees: linesToList(form.attendees.replace(/,/g, "\n")).map((name) => ({ name })),
        },
      }),
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <Field label="Type">
        <Select value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}>
          <option value="discovery">Discovery call</option>
          <option value="follow_up">Follow-up call</option>
        </Select>
      </Field>
      <Field label="When" hint="Pakistan time. Leave empty if not fixed yet.">
        <Input type="datetime-local" value={form.scheduled_at} onChange={(e) => setForm({ ...form, scheduled_at: e.target.value })} />
      </Field>
      <Field label="Attendees" hint="Comma separated">
        <Input value={form.attendees} onChange={(e) => setForm({ ...form, attendees: e.target.value })} dir="auto" />
      </Field>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Add meeting
        </Button>
      </div>
    </form>
  );
}

// ------------------------------------------------------------------ NDA (AA-04)
function NdaCard({ oppId, ndas, canWrite, refresh }: { oppId: string; ndas: Nda[]; canWrite: boolean; refresh: () => void }) {
  const create = useMutation({ mutationFn: () => api<Nda>(`/opportunities/${oppId}/nda`, { body: { fields: {} } }), onSuccess: refresh });
  const status = useMutation({
    mutationFn: ({ id, value }: { id: string; value: string }) => api<Nda>(`/ndas/${id}`, { method: "PATCH", body: { status: value } }),
    onSuccess: refresh,
  });
  const signed = useMutation({
    mutationFn: ({ id, file }: { id: string; file: File }) => {
      const form = new FormData();
      form.append("file", file);
      return api<Nda>(`/ndas/${id}/signed`, { form });
    },
    onSuccess: refresh,
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>NDA</CardTitle>
        <CardDescription>Filled from the NovuLabs template with the account and contact. You send it yourself.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {ndas.map((n) => (
          <div key={n.id} className="grid gap-2 rounded-md border border-border p-3" data-testid="nda">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={n.status === "signed" ? "success" : n.status === "sent" ? "default" : "secondary"}>{n.status}</Badge>
              <span className="text-muted-foreground">{formatDateTime(n.created_at)}</span>
              {n.file_id ? (
                <Button size="sm" variant="outline" onClick={() => download(n.file_id!)}>
                  <Download /> DOCX
                </Button>
              ) : null}
              {n.signed_file_id ? (
                <Button size="sm" variant="outline" onClick={() => download(n.signed_file_id!)}>
                  <Download /> Signed copy
                </Button>
              ) : null}
            </div>
            <p className="text-xs text-muted-foreground">
              {String(n.fields.client_name)} · {String(n.fields.contact_name)} · signatory {String(n.fields.signatory)}
            </p>
            {canWrite && n.status !== "signed" ? (
              <div className="flex flex-wrap items-center gap-2">
                {n.status === "draft" ? (
                  <Button size="sm" variant="outline" onClick={() => status.mutate({ id: n.id, value: "sent" })}>
                    <Send /> Mark as sent
                  </Button>
                ) : null}
                <label className="text-xs">
                  Upload signed copy{" "}
                  <input
                    type="file"
                    accept=".pdf,.docx,image/*"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) signed.mutate({ id: n.id, file: f });
                    }}
                  />
                </label>
              </div>
            ) : null}
          </div>
        ))}
        {!ndas.length ? <Empty>No NDA yet.</Empty> : null}
        <ErrorText error={create.error ?? status.error ?? signed.error} />
        {canWrite ? (
          <div>
            <Button size="sm" onClick={() => create.mutate()} disabled={create.isPending}>
              <FileText /> Generate NDA
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------------------------------ proposal (AA-06, AA-07)
type Draft = {
  executive_summary: string;
  understanding_of_needs: string;
  solution: string;
  scope_and_deliverables: string;
  work_breakdown: string;
  timeline: string;
  team: string;
  assumptions: string;
  commercials: string;
  support_model: string;
};

function toDraft(c: Partial<ProposalContent>): Draft {
  return {
    executive_summary: c.executive_summary ?? "",
    understanding_of_needs: c.understanding_of_needs ?? "",
    solution: c.solution ?? "",
    scope_and_deliverables: listToLines(c.scope_and_deliverables),
    work_breakdown: workToLines(c.work_breakdown),
    timeline: timelineToLines(c.timeline),
    team: teamToLines(c.team),
    assumptions: listToLines(c.assumptions),
    commercials: c.commercials ?? "",
    support_model: c.support_model ?? "",
  };
}

function EstimateTable({ v }: { v: ProposalVersion }) {
  const est = v.estimate;
  if (!est.rows?.length) return <Empty>No work breakdown yet, so no estimate.</Empty>;
  return (
    <div className="grid gap-2" data-testid="estimate">
      <Table>
        <THead>
          <TR className="hover:bg-transparent">
            <TH>Role</TH>
            <TH>Hours</TH>
            <TH>Rate ({est.currency})</TH>
            <TH>Amount</TH>
          </TR>
        </THead>
        <TBody>
          {est.rows.map((r) => (
            <TR key={r.role}>
              <TD>{r.role}</TD>
              <TD>{r.hours}</TD>
              <TD>{formatAmount(r.rate)}</TD>
              <TD>{formatAmount(r.amount)}</TD>
            </TR>
          ))}
        </TBody>
      </Table>
      <p className="text-sm font-medium">
        Total: {est.currency} {formatAmount(est.total)} · {est.total_hours} hours
      </p>
      {est.unknown_roles?.length ? (
        <p className="text-xs text-warning">Not priced (not in the rate card): {est.unknown_roles.join(", ")}. Fix the role names or add them to the rate card.</p>
      ) : null}
    </div>
  );
}

function ProposalCard({ ws, refresh }: { ws: Workspace; refresh: () => void }) {
  const proposal = ws.proposal;
  const [selected, setSelected] = useState<number | null>(null);
  // Unsaved edits belong to one version in one AI state; switching version drops them.
  const [edits, setEdits] = useState<{ key: string; draft: Draft; workErrors: number[] } | null>(null);
  const [decision, setDecision] = useState<"approve" | "return" | null>(null);
  const [comments, setComments] = useState("");
  const versions = proposal?.versions ?? [];
  const current = versions.find((v) => v.version === (selected ?? proposal?.current_version)) ?? versions[0];
  const isLatest = current?.version === proposal?.current_version;
  const editKey = current ? `${current.id}:${current.ai_status}` : "";
  const draft = edits?.key === editKey ? edits.draft : null;
  const workErrors = edits?.key === editKey ? edits.workErrors : [];
  const setDraft = (next: Draft | null) => setEdits(next ? { key: editKey, draft: next, workErrors: [] } : null);
  const setWorkErrors = (errors: number[]) => draft && setEdits({ key: editKey, draft, workErrors: errors });

  const onDone = () => {
    setDraft(null);
    refresh();
  };
  const create = useMutation({ mutationFn: () => api<Proposal>(`/opportunities/${ws.opportunity.id}/proposals`, { body: { generate: true } }), onSuccess: onDone });
  const newVersion = useMutation({
    mutationFn: (generate: boolean) => api<Proposal>(`/proposals/${proposal!.id}/versions`, { body: { generate } }),
    onSuccess: () => {
      setSelected(null);
      onDone();
    },
  });
  const save = useMutation({
    mutationFn: (content: Partial<ProposalContent>) =>
      api<ProposalVersion>(`/proposals/${proposal!.id}/versions/${current!.version}`, { method: "PATCH", body: { content } }),
    onSuccess: onDone,
  });
  const action = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) => api<Proposal>(`/proposals/${proposal!.id}/${path}`, { method: "POST", body: body ?? {} }),
    onSuccess: () => {
      setDecision(null);
      setComments("");
      onDone();
    },
  });
  const exportFile = useMutation({
    mutationFn: (format: "docx" | "pdf") =>
      api<{ file_id: string }>(`/proposals/${proposal!.id}/export`, { method: "POST", query: { format, version: current?.version } }),
    onSuccess: (r) => download(r.file_id),
  });
  const error = create.error ?? newVersion.error ?? save.error ?? action.error ?? exportFile.error;

  if (!proposal || !proposal.current_version) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Proposal</CardTitle>
          <CardDescription>The AI drafts it from the call notes, the research brief and the knowledge base. Costs come from the rate card.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-2">
          <ErrorText error={error} />
          {ws.can_write ? (
            <div>
              <Button onClick={() => create.mutate()} disabled={create.isPending}>
                <Sparkles /> Draft proposal
              </Button>
            </div>
          ) : (
            <Empty>No proposal yet.</Empty>
          )}
        </CardContent>
      </Card>
    );
  }
  const can = versionActions(proposal, isLatest ? current : undefined, { canWrite: ws.can_write, canApprove: ws.can_approve });
  const d = draft ?? (current ? toDraft(current.content) : null);
  const setD = (patch: Partial<Draft>) => d && setDraft({ ...d, ...patch });
  const submitEdits = () => {
    if (!d) return;
    const work = linesToWork(d.work_breakdown);
    setWorkErrors(work.errors);
    if (work.errors.length) return;
    save.mutate({
      executive_summary: d.executive_summary,
      understanding_of_needs: d.understanding_of_needs,
      solution: d.solution,
      scope_and_deliverables: linesToList(d.scope_and_deliverables),
      work_breakdown: work.items,
      timeline: linesToTimeline(d.timeline),
      team: linesToTeam(d.team),
      assumptions: linesToList(d.assumptions),
      commercials: d.commercials,
      support_model: d.support_model,
    });
  };
  const textField = (key: keyof Draft, label: string, rows = 3, hint?: string) => (
    <Field label={label} hint={hint}>
      <Textarea rows={rows} value={d?.[key] ?? ""} readOnly={!can.edit} onChange={(e) => setD({ [key]: e.target.value } as Partial<Draft>)} />
    </Field>
  );

  return (
    <Card data-testid="proposal">
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          {proposal.title}
          <Badge variant={["approved", "sent", "accepted"].includes(proposal.status) ? "success" : proposal.status === "rejected" ? "destructive" : "secondary"}>
            {proposal.status.replace("_", " ")}
          </Badge>
        </CardTitle>
        <CardDescription>Versions: an Architect submits, a Director approves or returns it. Only an approved version can be marked as sent.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Select className="w-auto" value={current?.version ?? ""} onChange={(e) => setSelected(Number(e.target.value))} aria-label="Version">
            {versions.map((v) => (
              <option key={v.id} value={v.version}>
                Version {v.version} — {v.status.replace("_", " ")}
              </option>
            ))}
          </Select>
          {current ? <StepBadge status={current.ai_status} /> : null}
          {current?.review_comments ? (
            <span className="text-muted-foreground" data-testid="review-comments">
              Director: “{current.review_comments}”
            </span>
          ) : null}
        </div>
        <AIProblemNote status={current?.ai_status} error={current?.ai_error} className="text-xs text-muted-foreground" />
        <ErrorText error={error} />
        <div className="flex flex-wrap gap-2">
          {can.submit ? (
            <Button size="sm" onClick={() => action.mutate({ path: "submit" })} disabled={action.isPending || draft !== null}>
              <Send /> Submit for approval
            </Button>
          ) : null}
          {can.decide ? (
            <>
              <Button size="sm" onClick={() => setDecision("approve")}>
                <CheckCircle2 /> Approve
              </Button>
              <Button size="sm" variant="outline" onClick={() => setDecision("return")}>
                <Undo2 /> Return with comments
              </Button>
            </>
          ) : null}
          {can.newVersion ? (
            <>
              <Button size="sm" variant="outline" onClick={() => newVersion.mutate(false)} disabled={newVersion.isPending}>
                <Plus /> New version
              </Button>
              <Button size="sm" variant="outline" onClick={() => newVersion.mutate(true)} disabled={newVersion.isPending}>
                <Sparkles /> New AI draft
              </Button>
            </>
          ) : null}
          <Button size="sm" variant="outline" onClick={() => exportFile.mutate("docx")} disabled={exportFile.isPending}>
            <Download /> DOCX
          </Button>
          <Button size="sm" variant="outline" onClick={() => exportFile.mutate("pdf")} disabled={exportFile.isPending}>
            <Download /> PDF
          </Button>
          {can.markSent ? (
            <Button size="sm" onClick={() => action.mutate({ path: "sent" })}>
              <Send /> Mark as sent
            </Button>
          ) : null}
          {can.outcome ? (
            <>
              <Button size="sm" variant="outline" onClick={() => action.mutate({ path: "outcome", body: { outcome: "accepted" } })}>
                Client accepted
              </Button>
              <Button size="sm" variant="outline" onClick={() => action.mutate({ path: "outcome", body: { outcome: "rejected" } })}>
                Client rejected
              </Button>
            </>
          ) : null}
        </div>
        {current && d && !BUSY.includes(current.ai_status) ? (
          <form
            className="grid gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              submitEdits();
            }}
          >
            {textField("executive_summary", "Executive summary", 4)}
            {textField("understanding_of_needs", "Understanding of needs")}
            {textField("solution", "Proposed solution", 5)}
            {textField("scope_and_deliverables", "Scope and deliverables", 4, "One per line")}
            {textField("work_breakdown", "Work breakdown", 6, "One per line: Phase | Task | Role | Hours. Roles must match the rate card.")}
            {workErrors.length ? <p className="text-xs text-destructive">Check line(s) {workErrors.join(", ")}: use Phase | Task | Role | Hours.</p> : null}
            <div className="grid gap-3 md:grid-cols-2">
              {textField("timeline", "Timeline", 3, "Phase | Weeks")}
              {textField("team", "Team", 3, "Role | Responsibility")}
            </div>
            {textField("assumptions", "Assumptions", 3, "One per line")}
            <div className="grid gap-3 md:grid-cols-2">
              {textField("commercials", "Commercials")}
              {textField("support_model", "Support model")}
            </div>
            {can.edit ? (
              <div className="flex justify-end gap-2">
                {draft ? (
                  <Button type="button" variant="ghost" onClick={() => setDraft(null)}>
                    Discard changes
                  </Button>
                ) : null}
                <Button type="submit" disabled={!draft || save.isPending}>
                  Save version {current.version}
                </Button>
              </div>
            ) : null}
          </form>
        ) : current && BUSY.includes(current.ai_status) ? (
          <Loading label="The AI is drafting this version…" />
        ) : null}
        {current ? <EstimateTable v={current} /> : null}
      </CardContent>
      <Dialog open={decision !== null} onClose={() => setDecision(null)} title={decision === "approve" ? "Approve this version" : "Return for changes"}>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            action.mutate({ path: decision === "approve" ? "approve" : "return", body: { comments: comments || null } });
          }}
        >
          <Field label={decision === "approve" ? "Comments (optional)" : "What needs to change"}>
            <Textarea rows={4} required={decision === "return"} value={comments} onChange={(e) => setComments(e.target.value)} />
          </Field>
          <div className="flex justify-end">
            <Button type="submit">{decision === "approve" ? "Approve" : "Return"}</Button>
          </div>
        </form>
      </Dialog>
    </Card>
  );
}

// Opportunity workspace (Section 9): brief, meetings, transcript and notes, NDA, proposal
// editor with versions, SLA timer and approval.
export default function OpportunityWorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const ws = useQuery({
    queryKey: ["workspace", id],
    queryFn: () => api<Workspace>(`/opportunities/${id}/workspace`),
    refetchInterval: (q) => {
      const d = q.state.data;
      if (!d) return false;
      const busy =
        d.inquiries.some((i) => BUSY.includes(i.brief_status)) ||
        d.meetings.some((m) => BUSY.includes(m.transcript_status) || BUSY.includes(m.notes_status)) ||
        (d.proposal?.versions ?? []).some((v) => BUSY.includes(v.ai_status));
      return busy ? 3000 : false;
    },
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["workspace", id] });
  if (ws.isLoading) return <Loading />;
  if (!ws.data) return <ErrorText error={ws.error} />;
  const { opportunity: opp, account, contact } = ws.data;
  const inquiry = ws.data.inquiries[0];
  return (
    <>
      <PageHeader
        title={opp.title}
        description={`${oppStageLabel(opp.stage)} · owner ${opp.owner_name ?? "nobody"}${contact ? ` · contact ${contact.name}${contact.designation ? `, ${contact.designation}` : ""}` : ""}`}
        actions={
          <>
            {account ? (
              <Button asChild variant="outline">
                <Link href={`/accounts/${account.id}`}>{account.name}</Link>
              </Button>
            ) : null}
            <Button asChild variant="outline">
              <Link href="/pipeline">Pipeline</Link>
            </Button>
          </>
        }
      />
      {opp.confidential ? (
        <p className="mb-4 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm">
          Confidential: nothing about this opportunity is sent to the AI. Notes and proposals are written by hand.
        </p>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="grid content-start gap-4 lg:col-span-2">
          {inquiry ? (
            <Card>
              <CardHeader>
                <CardTitle>Inquiry</CardTitle>
                <CardDescription>
                  {formatDateTime(inquiry.received_at)} · {inquiry.routing_reason}
                </CardDescription>
              </CardHeader>
              <CardContent className="grid gap-4">
                <p className="whitespace-pre-wrap text-sm" dir="auto">
                  {inquiry.message}
                </p>
                <BriefView brief={inquiry.brief} status={inquiry.brief_status} error={inquiry.brief_error} />
                <ReplyDraft inquiryId={inquiry.id} />
              </CardContent>
            </Card>
          ) : null}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Mic className="size-4" /> Meetings
              </CardTitle>
              <CardDescription>Upload the recording or paste notes; marking the discovery call as held starts the SLA.</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3">
              {ws.data.meetings.length ? (
                <ol className="grid gap-3">
                  {ws.data.meetings.map((m) => (
                    <MeetingItem key={m.id} m={m} canWrite={ws.data.can_write} confidential={opp.confidential} refresh={refresh} />
                  ))}
                </ol>
              ) : (
                <Empty>No meetings yet.</Empty>
              )}
              {ws.data.can_write ? (
                <div>
                  <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
                    <Plus /> Add meeting
                  </Button>
                </div>
              ) : null}
            </CardContent>
          </Card>
          <ProposalCard ws={ws.data} refresh={refresh} />
        </div>
        <div className="grid content-start gap-4">
          <SlaCard proposal={ws.data.proposal} />
          <NdaCard oppId={opp.id} ndas={ws.data.ndas} canWrite={ws.data.can_write} refresh={refresh} />
        </div>
      </div>
      <Dialog open={adding} onClose={() => setAdding(false)} title="Add a meeting">
        <NewMeeting
          oppId={opp.id}
          onDone={() => {
            setAdding(false);
            refresh();
          }}
        />
      </Dialog>
    </>
  );
}
