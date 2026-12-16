"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, PlugZap, RefreshCw } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import type { SmtpStatus } from "@/lib/pilot";
import { formatDateTime } from "@/lib/utils";

type Mailbox = {
  id: string;
  email: string;
  imap_host: string | null;
  imap_port: number;
  smtp_host: string | null;
  smtp_port: number;
  username: string;
  secret_ref: string;
  folders: string[];
  daily_limit: number;
  is_active: boolean;
  log_emails: boolean;
  purpose: "log" | "inquiries";
  use_for_outreach: boolean;
  last_polled_at: string | null;
  last_error: string | null;
  password_set: boolean;
};

function MailboxForm({ box, onDone }: { box?: Mailbox; onDone: () => void }) {
  const [v, setV] = useState({
    email: box?.email ?? "",
    imap_host: box?.imap_host ?? "",
    imap_port: String(box?.imap_port ?? 993),
    username: box?.username ?? "",
    secret_ref: box?.secret_ref ?? "",
    folders: (box?.folders ?? ["INBOX"]).join(", "),
    is_active: box?.is_active ?? true,
    log_emails: box?.log_emails ?? true,
    purpose: box?.purpose ?? "log",
    smtp_host: box?.smtp_host ?? "",
    smtp_port: String(box?.smtp_port ?? 587),
    daily_limit: String(box?.daily_limit ?? 40),
    use_for_outreach: box?.use_for_outreach ?? false,
  });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const save = useMutation({
    mutationFn: () => {
      const body = {
        imap_host: v.imap_host || null,
        imap_port: Number(v.imap_port),
        username: v.username || null,
        secret_ref: v.secret_ref,
        folders: v.folders.split(",").map((f) => f.trim()).filter(Boolean),
        is_active: v.is_active,
        log_emails: v.log_emails,
        purpose: v.purpose,
        smtp_host: v.smtp_host || null,
        smtp_port: Number(v.smtp_port),
        daily_limit: Number(v.daily_limit),
        use_for_outreach: v.use_for_outreach,
      };
      return box ? api(`/mailboxes/${box.id}`, { method: "PATCH", body }) : api("/mailboxes", { method: "POST", body: { ...body, email: v.email } });
    },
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
      <Field label="E-mail address">
        <Input type="email" required disabled={!!box} value={v.email} onChange={(e) => set({ email: e.target.value })} />
      </Field>
      <div className="grid gap-4 md:grid-cols-3">
        <Field label="IMAP host">
          <Input value={v.imap_host} onChange={(e) => set({ imap_host: e.target.value })} placeholder="imap.example.com" />
        </Field>
        <Field label="IMAP port">
          <Input type="number" min={1} max={65535} value={v.imap_port} onChange={(e) => set({ imap_port: e.target.value })} />
        </Field>
      </div>
      <Field label="Username" hint="Leave empty to use the e-mail address.">
        <Input value={v.username} onChange={(e) => set({ username: e.target.value })} />
      </Field>
      <Field
        label="Password environment variable"
        hint="The name of the variable in the server's .env that holds the password, e.g. MAILBOX_SALES_PASSWORD. The password itself is never stored in the database."
      >
        <Input required pattern="[A-Z][A-Z0-9_]{2,99}" value={v.secret_ref} onChange={(e) => set({ secret_ref: e.target.value.toUpperCase() })} />
      </Field>
      <Field label="Folders" hint="Comma separated, e.g. INBOX, Sent">
        <Input value={v.folders} onChange={(e) => set({ folders: e.target.value })} />
      </Field>
      <Field label="Purpose" hint="An inquiries mailbox (e.g. info@) turns each new sender's e-mail into an inquiry with an account, contact, opportunity and research brief (AA-01).">
        <Select value={v.purpose} onChange={(e) => set({ purpose: e.target.value as "log" | "inquiries" })}>
          <option value="log">Log e-mails only</option>
          <option value="inquiries">Inquiries mailbox (info@)</option>
        </Select>
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={v.log_emails} onChange={(e) => set({ log_emails: e.target.checked })} />
        Log e-mails with known contacts on the account timeline
      </label>
      <div className="grid gap-4 md:grid-cols-3">
        <Field label="SMTP host" hint="Needed to send outreach.">
          <Input value={v.smtp_host} onChange={(e) => set({ smtp_host: e.target.value })} placeholder="smtp.example.com" />
        </Field>
        <Field label="SMTP port" hint="587 STARTTLS or 465 TLS">
          <Input type="number" min={1} max={65535} value={v.smtp_port} onChange={(e) => set({ smtp_port: e.target.value })} />
        </Field>
        <Field label="Outreach e-mails per day">
          <Input type="number" min={0} max={2000} value={v.daily_limit} onChange={(e) => set({ daily_limit: e.target.value })} />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={v.use_for_outreach} onChange={(e) => set({ use_for_outreach: e.target.checked })} />
        Use for Product Lane outreach (sends approved sequences; replies and bounces are read over IMAP)
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={v.is_active} onChange={(e) => set({ is_active: e.target.checked })} />
        Active
      </label>
      <ErrorText error={save.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          {box ? "Save" : "Add mailbox"}
        </Button>
      </div>
    </form>
  );
}

// Alert e-mail (ENG-02): the SMTP account from the server's .env, with a test that names the
// problem in plain words (wrong password, wrong port, hourly limit).
function SmtpCard({ canWrite }: { canWrite: boolean }) {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["smtp-status"], queryFn: () => api<SmtpStatus>("/mail/smtp") });
  const test = useMutation({
    mutationFn: () => api<{ ok: boolean; message: string }>("/mail/smtp/test", { method: "POST" }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["smtp-status"] }),
  });
  const s = status.data;
  return (
    <Card className="mb-4">
      <CardContent className="grid gap-3 pt-5 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-semibold">Alert e-mail (SMTP)</h2>
          {s ? (
            s.configured ? (
              <Badge variant="success">Set up</Badge>
            ) : (
              <Badge variant="destructive">SMTP_HOST missing</Badge>
            )
          ) : null}
          {canWrite ? (
            <Button size="sm" variant="outline" className="ml-auto" onClick={() => test.mutate()} disabled={test.isPending || !s?.configured}>
              <PlugZap /> Send test e-mail to me
            </Button>
          ) : null}
        </div>
        {s?.configured ? (
          <p className="text-muted-foreground">
            {s.host}:{s.port} ({s.security === "ssl" ? "SSL" : s.security === "starttls" ? "STARTTLS" : "no encryption"}), from{" "}
            <code>{s.sender}</code>. Login {s.username_set && s.password_set ? "set" : "not set"}. Alerts per hour: {s.sent_last_hour} of{" "}
            {s.alerts_per_hour}
            {s.waiting ? `, ${s.waiting} waiting for the next hour` : ""}.
          </p>
        ) : (
          <p className="text-muted-foreground">Set SMTP_HOST, SMTP_PORT, SMTP_USERNAME and SMTP_PASSWORD in the server .env, then restart the API and worker.</p>
        )}
        {s?.last_failure ? (
          <p className="text-destructive" role="alert">
            Last failure ({formatDateTime(s.last_failure.at)}): {s.last_failure.error}
          </p>
        ) : null}
        {test.isSuccess ? <p role="status">{test.data.message}</p> : null}
        <ErrorText error={test.error} />
      </CardContent>
    </Card>
  );
}

// Mailboxes (AM-09): read-only IMAP polling that logs e-mails with known contacts as interactions.
export default function MailboxesPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "settings", "W");
  const [dialog, setDialog] = useState<{ box?: Mailbox } | null>(null);
  const boxes = useQuery({ queryKey: ["mailboxes"], queryFn: () => api<Mailbox[]>("/mailboxes") });
  const poll = useMutation({
    mutationFn: (id: string) => api<Record<string, number>>(`/mailboxes/${id}/poll`, { method: "POST" }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["mailboxes"] }),
  });
  const testBox = useMutation({
    mutationFn: (id: string) => api<{ ok: boolean; message: string }>(`/mailboxes/${id}/test`, { method: "POST" }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["mailboxes"] }),
  });
  const refresh = () => {
    setDialog(null);
    qc.invalidateQueries({ queryKey: ["mailboxes"] });
  };
  return (
    <>
      <PageHeader
        title="Mailboxes"
        description="Shared mailboxes read over IMAP every 5 minutes. Messages are only read, never changed or deleted."
        actions={
          canWrite ? (
            <Button onClick={() => setDialog({})}>
              <Plus /> Add mailbox
            </Button>
          ) : null
        }
      />
      <SmtpCard canWrite={canWrite} />
      <ErrorText error={boxes.error ?? poll.error} />
      {testBox.isSuccess ? (
        <p className="mb-3 text-sm" role="status">
          {testBox.data.message}
        </p>
      ) : null}
      <ErrorText error={testBox.error} />
      {poll.data ? (
        <p className="mb-3 text-sm" role="status">
          Poll finished: {Object.entries(poll.data).map(([k, n]) => `${n} ${k}`).join(", ")}.
        </p>
      ) : null}
      <Card>
        <CardContent className="pt-5">
          {boxes.isLoading ? (
            <Loading />
          ) : boxes.data?.length ? (
            <Table>
              <THead>
                <TR className="hover:bg-transparent">
                  <TH>Mailbox</TH>
                  <TH>Server</TH>
                  <TH>Folders</TH>
                  <TH>Password</TH>
                  <TH>Last polled</TH>
                  <TH />
                </TR>
              </THead>
              <TBody>
                {boxes.data.map((b) => (
                  <TR key={b.id}>
                    <TD className="font-medium">
                      {b.email} {b.is_active ? null : <Badge variant="outline">Inactive</Badge>}
                    </TD>
                    <TD className="text-xs">{b.imap_host ? `${b.imap_host}:${b.imap_port}` : "—"}</TD>
                    <TD className="text-xs">{b.folders.join(", ")}</TD>
                    <TD>
                      {b.password_set ? (
                        <Badge variant="success">{b.secret_ref} set</Badge>
                      ) : (
                        <Badge variant="destructive" title="Add this variable to the server's .env and restart the worker">
                          {b.secret_ref} missing
                        </Badge>
                      )}
                    </TD>
                    <TD className="text-xs">
                      {formatDateTime(b.last_polled_at)}
                      {b.last_error ? <p className="text-destructive">{b.last_error}</p> : null}
                    </TD>
                    <TD>
                      {canWrite ? (
                        <div className="flex gap-1">
                          <Button size="icon" variant="ghost" aria-label={`Test connection to ${b.email}`} title="Test the login without reading mail" disabled={testBox.isPending} onClick={() => testBox.mutate(b.id)}>
                            <PlugZap />
                          </Button>
                          <Button size="icon" variant="ghost" aria-label={`Poll ${b.email} now`} disabled={poll.isPending} onClick={() => poll.mutate(b.id)}>
                            <RefreshCw />
                          </Button>
                          <Button size="icon" variant="ghost" aria-label={`Edit ${b.email}`} onClick={() => setDialog({ box: b })}>
                            <Pencil />
                          </Button>
                        </div>
                      ) : null}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          ) : (
            <Empty>No mailboxes yet.</Empty>
          )}
        </CardContent>
      </Card>
      <Dialog open={dialog !== null} onClose={() => setDialog(null)} title={dialog?.box ? "Edit mailbox" : "Add a mailbox"} className="max-w-xl">
        {dialog ? <MailboxForm box={dialog.box} onDone={refresh} /> : null}
      </Dialog>
    </>
  );
}
