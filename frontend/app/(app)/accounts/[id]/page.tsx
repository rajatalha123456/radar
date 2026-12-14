"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Mail, Pencil, Plus, Sparkles } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ContactForm } from "@/components/contact-form";
import { AccountTypeSelect, SectorBadges, SectorPicker } from "@/components/sector-picker";
import { ScoreBadge } from "@/components/tender-badges";
import { TenderTable } from "@/components/tender-table";
import { TaskForm, TaskList } from "@/components/tasks";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { AIProblemNote, Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import {
  type AccountDetail,
  ACCOUNT_STATUSES,
  type Contact,
  formatOppValue,
  INTERACTION_TYPES,
  OPP_SOURCES,
  type Opportunity,
  oppStageLabel,
  personName,
  type Task,
  type TimelineItem,
  type Warmth,
  warmthVariant,
} from "@/lib/accounts";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { usePeople } from "@/lib/people";
import { can } from "@/lib/permissions";
import { websiteSummary } from "@/lib/signals";
import { humanize } from "@/lib/tenders";
import { formatDate, formatDateTime } from "@/lib/utils";

function EditAccount({ a, onDone }: { a: AccountDetail; onDone: () => void }) {
  const people = usePeople();
  const [v, setV] = useState({
    name: a.name,
    type: a.type,
    sectors: a.sectors,
    status: a.status,
    tier: a.tier ?? "",
    owner_id: a.owner_id ?? "",
    city: a.city ?? "",
    website: a.website ?? "",
    regulator: a.regulator ?? "",
    confidential: a.confidential,
    notes: a.notes ?? "",
  });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const save = useMutation({
    mutationFn: () =>
      api(`/accounts/${a.id}`, {
        method: "PATCH",
        body: {
          ...v,
          tier: v.tier || null,
          owner_id: v.owner_id || null,
          city: v.city || null,
          website: v.website || null,
          regulator: v.regulator || null,
          notes: v.notes || null,
        },
      }),
    onSuccess: onDone,
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <Field label="Name">
        <Input required value={v.name} onChange={(e) => set({ name: e.target.value })} dir="auto" />
      </Field>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Account type">
          <AccountTypeSelect value={v.type} onChange={(type) => set({ type })} />
        </Field>
        <Field label="Status">
          <Select value={v.status} onChange={(e) => set({ status: e.target.value })}>
            {ACCOUNT_STATUSES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Owner">
          <Select value={v.owner_id} onChange={(e) => set({ owner_id: e.target.value })}>
            <option value="">—</option>
            {people.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Tier">
          <Select value={v.tier} onChange={(e) => set({ tier: e.target.value })}>
            <option value="">—</option>
            <option value="A">A</option>
            <option value="B">B</option>
            <option value="C">C</option>
          </Select>
        </Field>
        <Field label="City">
          <Input value={v.city} onChange={(e) => set({ city: e.target.value })} />
        </Field>
        <Field label="Regulator">
          <Input value={v.regulator} onChange={(e) => set({ regulator: e.target.value })} />
        </Field>
      </div>
      <Field label="Website">
        <Input type="url" value={v.website} onChange={(e) => set({ website: e.target.value })} />
      </Field>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Sectors</span>
        <SectorPicker value={v.sectors} onChange={(sectors) => set({ sectors })} />
      </div>
      <Field label="Notes">
        <Textarea rows={3} value={v.notes} onChange={(e) => set({ notes: e.target.value })} />
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={v.confidential} onChange={(e) => set({ confidential: e.target.checked })} />
        Confidential (AI features are off for this account)
      </label>
      <ErrorText error={save.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          Save
        </Button>
      </div>
    </form>
  );
}

function OpportunityForm({ accountId, onDone }: { accountId: string; onDone: () => void }) {
  const [v, setV] = useState({ title: "", value: "", currency: "PKR", source: "", expected_close: "", products: "" });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const create = useMutation({
    mutationFn: () =>
      api<Opportunity>("/opportunities", {
        method: "POST",
        body: {
          account_id: accountId,
          title: v.title,
          value: v.value || null,
          currency: v.currency,
          source: v.source || null,
          expected_close: v.expected_close || null,
          products: v.products
            .split(",")
            .map((p) => p.trim())
            .filter(Boolean),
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
      <Field label="Title">
        <Input required minLength={2} value={v.title} onChange={(e) => set({ title: e.target.value })} dir="auto" />
      </Field>
      <div className="grid gap-4 md:grid-cols-3">
        <Field label="Value">
          <Input type="number" min={0} step="any" value={v.value} onChange={(e) => set({ value: e.target.value })} />
        </Field>
        <Field label="Currency">
          <Select value={v.currency} onChange={(e) => set({ currency: e.target.value })}>
            <option value="PKR">PKR</option>
            <option value="USD">USD</option>
          </Select>
        </Field>
        <Field label="Source">
          <Select value={v.source} onChange={(e) => set({ source: e.target.value })}>
            <option value="">—</option>
            {OPP_SOURCES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Expected close">
          <Input type="date" value={v.expected_close} onChange={(e) => set({ expected_close: e.target.value })} />
        </Field>
        <Field label="Products or services" hint="Comma separated">
          <Input value={v.products} onChange={(e) => set({ products: e.target.value })} />
        </Field>
      </div>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Add opportunity
        </Button>
      </div>
    </form>
  );
}

function LogInteraction({ accountId, contacts, onDone }: { accountId: string; contacts: Contact[]; onDone: () => void }) {
  const [v, setV] = useState({ type: "call", contact_id: "", subject: "", body: "" });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const log = useMutation({
    mutationFn: () =>
      api("/interactions", {
        method: "POST",
        body: { account_id: accountId, type: v.type, contact_id: v.contact_id || null, subject: v.subject || null, body: v.body },
      }),
    onSuccess: () => {
      setV({ type: v.type, contact_id: "", subject: "", body: "" });
      onDone();
    },
  });
  return (
    <form
      className="grid gap-2 rounded-md border border-border p-3"
      onSubmit={(e) => {
        e.preventDefault();
        log.mutate();
      }}
    >
      <div className="grid gap-2 md:grid-cols-[8rem_1fr_2fr]">
        <Select value={v.type} onChange={(e) => set({ type: e.target.value })} aria-label="Interaction type">
          {INTERACTION_TYPES.map((t) => (
            <option key={t} value={t}>
              {humanize(t)}
            </option>
          ))}
        </Select>
        <Select value={v.contact_id} onChange={(e) => set({ contact_id: e.target.value })} aria-label="With contact">
          <option value="">No contact</option>
          {contacts.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
        <Input required value={v.subject} onChange={(e) => set({ subject: e.target.value })} placeholder="Subject" aria-label="Subject" dir="auto" />
      </div>
      <Textarea rows={2} value={v.body} onChange={(e) => set({ body: e.target.value })} placeholder="Notes" aria-label="Notes" />
      <ErrorText error={log.error} />
      <div className="flex justify-end">
        <Button type="submit" size="sm" disabled={log.isPending}>
          Log interaction
        </Button>
      </div>
    </form>
  );
}

function Timeline({ items }: { items: TimelineItem[] }) {
  if (!items.length) return <Empty>No interactions or signals yet.</Empty>;
  return (
    <ol className="grid gap-3 border-l border-border pl-4 text-sm">
      {items.map((i) => (
        <li key={`${i.kind}-${i.id}`} className="relative">
          <span className="absolute -left-[1.3rem] top-1.5 size-2 rounded-full bg-primary" />
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={i.kind === "signal" ? "warning" : "secondary"}>
              {i.kind === "signal" ? `${humanize(i.type)} signal` : humanize(i.type)}
            </Badge>
            {i.direction ? <span className="text-xs text-muted-foreground">{i.direction === "in" ? "received" : "sent"}</span> : null}
            {i.score !== null ? <ScoreBadge score={i.score} /> : null}
            <span className="text-xs text-muted-foreground">{formatDateTime(i.occurred_at)}</span>
            {i.contact_name ? <span className="text-xs">with {i.contact_name}</span> : null}
          </div>
          {i.link ? (
            <Link href={i.link} className="mt-1 block font-medium hover:underline" dir="auto">
              {i.title}
            </Link>
          ) : (
            <p className="mt-1 font-medium" dir="auto">
              {i.title}
            </p>
          )}
          {i.body && i.body !== i.title ? (
            <p className="line-clamp-3 whitespace-pre-line text-muted-foreground" dir="auto">
              {i.body}
            </p>
          ) : null}
        </li>
      ))}
    </ol>
  );
}

// A suggestion or an AI failure stored after "Suggest" was pressed (5 s of clock difference allowed).
function nbaAnswered(a: AccountDetail | undefined, askedAt: number): boolean {
  const newer = (at: string | null | undefined) => !!at && new Date(at).getTime() >= askedAt - 5_000;
  return !!a && (newer(a.next_best_action_at) || newer(a.next_best_action_problem?.at));
}

export default function AccountPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const people = usePeople();
  const canWrite = can(me, "accounts", "W");
  const [dialog, setDialog] = useState<"edit" | "contact" | "opportunity" | "task" | null>(null);
  // When "Suggest" was pressed; the card waits until a newer suggestion or AI failure appears.
  const [nbaAskedAt, setNbaAskedAt] = useState<number | null>(null);
  const [nbaTimedOut, setNbaTimedOut] = useState(false);

  const account = useQuery({
    queryKey: ["accounts", "item", id],
    queryFn: () => api<AccountDetail>(`/accounts/${id}`),
    refetchInterval: (q) =>
      nbaAskedAt !== null && !nbaTimedOut && !nbaAnswered(q.state.data, nbaAskedAt) ? 2000 : false,
  });
  const nbaDone = nbaAskedAt === null || nbaAnswered(account.data, nbaAskedAt);
  const waitingNba = !nbaDone && !nbaTimedOut;
  const nbaSlow = !nbaDone && nbaTimedOut;
  const timeline = useQuery({ queryKey: ["accounts", "timeline", id], queryFn: () => api<TimelineItem[]>(`/accounts/${id}/timeline`) });
  const contacts = useQuery({ queryKey: ["accounts", "contacts", id], queryFn: () => api<Contact[]>(`/accounts/${id}/contacts`) });
  const opps = useQuery({ queryKey: ["accounts", "opps", id], queryFn: () => api<Opportunity[]>(`/accounts/${id}/opportunities`) });
  const tasks = useQuery({ queryKey: ["accounts", "tasks", id], queryFn: () => api<Task[]>(`/accounts/${id}/tasks`) });
  const warmth = useQuery({ queryKey: ["accounts", "warmth", id], queryFn: () => api<Warmth>(`/accounts/${id}/warmth`) });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["accounts"] });
    setDialog(null);
  };
  const nba = useMutation({
    mutationFn: () => api(`/accounts/${id}/next-best-action`, { method: "POST" }),
    onSuccess: () => {
      setNbaTimedOut(false);
      setNbaAskedAt(Date.now());
    },
  });
  useEffect(() => {
    if (nbaDone || nbaTimedOut || nbaAskedAt === null) return;
    const timer = setTimeout(() => setNbaTimedOut(true), Math.max(0, nbaAskedAt + 60_000 - Date.now()));
    return () => clearTimeout(timer);
  }, [nbaAskedAt, nbaDone, nbaTimedOut]);

  const checkSite = useMutation({
    mutationFn: () => api(`/accounts/${id}/website-check`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["accounts"] }),
  });

  if (account.isLoading) return <Loading />;
  if (!account.data) return <ErrorText error={account.error} />;
  const a = account.data;

  return (
    <>
      <Link href="/accounts" className="mb-3 inline-block text-sm text-muted-foreground hover:underline">
        ← Accounts
      </Link>
      <PageHeader
        title={a.name}
        description={[a.type_name, a.regulator, a.city, a.country].filter(Boolean).join(" · ")}
        actions={
          canWrite ? (
            <Button variant="outline" onClick={() => setDialog("edit")}>
              <Pencil /> Edit
            </Button>
          ) : null
        }
      />
      <div className="grid gap-6 xl:grid-cols-[3fr_2fr]">
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Timeline</CardTitle>
              <CardDescription>E-mails, calls, meetings, notes and tender or regulatory signals (AM-04).</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              {canWrite ? (
                <LogInteraction accountId={a.id} contacts={contacts.data ?? []} onDone={() => qc.invalidateQueries({ queryKey: ["accounts"] })} />
              ) : null}
              {timeline.isLoading ? <Loading /> : <Timeline items={timeline.data ?? []} />}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle>Opportunities</CardTitle>
                {canWrite ? (
                  <Button size="sm" variant="outline" onClick={() => setDialog("opportunity")}>
                    <Plus /> Add
                  </Button>
                ) : null}
              </div>
            </CardHeader>
            <CardContent>
              {opps.data?.length ? (
                <ul className="grid gap-2 text-sm">
                  {opps.data.map((o) => (
                    <li key={o.id} className="flex items-center justify-between gap-3">
                      <Link href={`/pipeline?opportunity=${o.id}`} className="font-medium hover:underline" dir="auto">
                        {o.title}
                      </Link>
                      <span className="flex shrink-0 items-center gap-2 text-xs">
                        <Badge variant="secondary">{oppStageLabel(o.stage)}</Badge>
                        {formatOppValue(o)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty>No opportunities yet.</Empty>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Tenders</CardTitle>
            </CardHeader>
            <CardContent>
              <TenderTable items={a.tenders} />
            </CardContent>
          </Card>
        </div>
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <CardTitle>Next best action</CardTitle>
                {canWrite && !a.confidential ? (
                  <Button size="sm" variant="outline" onClick={() => nba.mutate()} disabled={nba.isPending || waitingNba}>
                    <Sparkles /> {a.next_best_action ? "Suggest again" : "Suggest"}
                  </Button>
                ) : null}
              </div>
              <CardDescription>
                AI suggestion from the timeline, deals and tasks (AM-08).{" "}
                {a.confidential ? "AI is off for this confidential account." : null}
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-2 text-sm">
              <ErrorText error={nba.error} />
              {waitingNba ? <Loading label="Asking the AI…" /> : null}
              {!waitingNba && a.next_best_action_problem ? (
                <AIProblemNote status={a.next_best_action_problem.status} error={a.next_best_action_problem.error} />
              ) : null}
              {!waitingNba && nbaSlow && !a.next_best_action_problem ? (
                <p className="text-sm text-muted-foreground">
                  No answer from the AI yet. It may still arrive: refresh the page in a minute.
                </p>
              ) : null}
              {a.next_best_action ? (
                <>
                  <p className="font-medium" dir="auto">
                    {a.next_best_action.action}
                  </p>
                  {a.next_best_action.reason ? <p className="text-muted-foreground">{a.next_best_action.reason}</p> : null}
                  <p className="text-xs text-muted-foreground">
                    {a.next_best_action.channel ? `${humanize(a.next_best_action.channel)} · ` : ""}
                    {a.next_best_action.due_in_days !== null ? `within ${a.next_best_action.due_in_days} days · ` : ""}
                    suggested {formatDateTime(a.next_best_action_at)}
                  </p>
                </>
              ) : !waitingNba ? (
                <Empty>No suggestion yet.</Empty>
              ) : null}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                Warmth <Badge variant={warmthVariant(warmth.data?.score)}>{warmth.data?.score ?? "—"}</Badge>
              </CardTitle>
              <CardDescription>0-100 from recent contact, activity, open deals and new signals (AM-07).</CardDescription>
            </CardHeader>
            <CardContent>
              <dl className="grid grid-cols-[7rem_1fr] gap-y-1 text-sm">
                {Object.entries(warmth.data?.components ?? {}).map(([k, val]) => (
                  <div key={k} className="contents">
                    <dt className="text-muted-foreground">{humanize(k)}</dt>
                    <dd>{val}</dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Details</CardTitle>
            </CardHeader>
            <CardContent>
              <dl className="grid grid-cols-[7rem_1fr] gap-y-1 text-sm">
                <dt className="text-muted-foreground">Status</dt>
                <dd>{humanize(a.status)}</dd>
                <dt className="text-muted-foreground">Owner</dt>
                <dd>{personName(a.owner_id, people.data)}</dd>
                <dt className="text-muted-foreground">Sectors</dt>
                <dd>
                  <SectorBadges slugs={a.sectors} />
                </dd>
                <dt className="text-muted-foreground">Tier</dt>
                <dd>{a.tier ?? "—"}</dd>
                <dt className="text-muted-foreground">Website</dt>
                <dd className="truncate">
                  {a.website ? (
                    <a href={a.website} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-primary hover:underline">
                      {a.website} <ExternalLink className="size-3" />
                    </a>
                  ) : (
                    "—"
                  )}
                </dd>
                <dt className="text-muted-foreground">Added by</dt>
                <dd>{humanize(a.origin)}</dd>
                {a.confidential ? (
                  <>
                    <dt className="text-muted-foreground">Privacy</dt>
                    <dd>
                      <Badge variant="warning">Confidential</Badge>
                    </dd>
                  </>
                ) : null}
              </dl>
              {a.notes ? (
                <p className="mt-3 whitespace-pre-line text-sm" dir="auto">
                  {a.notes}
                </p>
              ) : null}
            </CardContent>
          </Card>
          {a.website ? (
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between gap-2">
                  <CardTitle>Website check</CardTitle>
                  {canWrite ? (
                    <Button size="sm" variant="outline" onClick={() => checkSite.mutate()} disabled={checkSite.isPending}>
                      {checkSite.isPending ? "Checking…" : "Check now"}
                    </Button>
                  ) : null}
                </div>
                <CardDescription>HTTPS, speed, mobile, age and technology of the public home page (SG-03).</CardDescription>
              </CardHeader>
              <CardContent className="grid gap-1 text-sm">
                <p data-testid="website-result">{websiteSummary(a.website_check)}</p>
                {a.website_checked_at ? <p className="text-xs text-muted-foreground">Checked {formatDateTime(a.website_checked_at)}</p> : null}
                {a.website_check?.technologies?.length ? <p className="text-xs">Technology: {a.website_check.technologies.join(", ")}</p> : null}
                <ErrorText error={checkSite.error} />
              </CardContent>
            </Card>
          ) : null}
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle>Contacts</CardTitle>
                {canWrite ? (
                  <Button size="sm" variant="outline" onClick={() => setDialog("contact")}>
                    <Plus /> Add
                  </Button>
                ) : null}
              </div>
            </CardHeader>
            <CardContent>
              {contacts.data?.length ? (
                <ul className="grid gap-2 text-sm">
                  {contacts.data.map((c) => (
                    <li key={c.id}>
                      <p className="font-medium" dir="auto">
                        {c.name} {c.do_not_contact ? <Badge variant="destructive">do not contact</Badge> : null}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {[c.designation, c.buying_role ? humanize(c.buying_role) : null].filter(Boolean).join(" · ") || "—"}
                      </p>
                      {c.email ? (
                        <p className="flex items-center gap-1 text-xs">
                          <Mail className="size-3" /> {c.email}
                        </p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty>No contacts yet.</Empty>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle>Open tasks</CardTitle>
                {canWrite ? (
                  <Button size="sm" variant="outline" onClick={() => setDialog("task")}>
                    <Plus /> Add
                  </Button>
                ) : null}
              </div>
            </CardHeader>
            <CardContent>
              <TaskList tasks={tasks.data ?? []} people={people.data ?? []} onChanged={() => qc.invalidateQueries({ queryKey: ["accounts"] })} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Signals</CardTitle>
            </CardHeader>
            <CardContent>
              {a.signals.length === 0 ? <Empty>No signals yet.</Empty> : null}
              <ul className="grid gap-3 text-sm">
                {a.signals.map((s) => (
                  <li key={s.id}>
                    <div className="flex items-center gap-2">
                      <Badge variant="secondary">{humanize(s.signal_type)}</Badge>
                      {s.score !== null ? <ScoreBadge score={s.score} /> : null}
                    </div>
                    {s.ref_id && (s.ref_type === "tender" || s.ref_type === "regulatory_item") ? (
                      <Link
                        href={s.ref_type === "tender" ? `/tenders/${s.ref_id}` : `/regulatory/${s.ref_id}`}
                        className="mt-1 block hover:underline"
                        dir="auto"
                      >
                        {s.summary}
                      </Link>
                    ) : (
                      <p className="mt-1" dir="auto">
                        {s.summary}
                      </p>
                    )}
                    <p className="text-xs text-muted-foreground">{formatDate(s.created_at)}</p>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>
      </div>
      <Dialog open={dialog === "edit"} onClose={() => setDialog(null)} title="Edit account" className="max-w-2xl">
        {dialog === "edit" ? <EditAccount a={a} onDone={refresh} /> : null}
      </Dialog>
      <Dialog open={dialog === "contact"} onClose={() => setDialog(null)} title="Add a contact" className="max-w-2xl">
        {dialog === "contact" ? <ContactForm accountId={a.id} onDone={refresh} /> : null}
      </Dialog>
      <Dialog open={dialog === "opportunity"} onClose={() => setDialog(null)} title="Add an opportunity" className="max-w-2xl">
        {dialog === "opportunity" ? <OpportunityForm accountId={a.id} onDone={refresh} /> : null}
      </Dialog>
      <Dialog open={dialog === "task"} onClose={() => setDialog(null)} title="Add a task">
        {dialog === "task" ? <TaskForm entityType="account" entityId={a.id} onDone={refresh} /> : null}
      </Dialog>
    </>
  );
}
