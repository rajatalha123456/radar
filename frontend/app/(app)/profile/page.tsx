"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/input";
import { api, type Me } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { roleLabel } from "@/lib/permissions";
import type { TestAlertResult } from "@/lib/pilot";

const EVENTS = [
  { key: "kb_doc_expiry", label: "Company document expiring", defaults: ["in_app", "email"] },
  { key: "job_failed", label: "Background job failed (admins)", defaults: ["in_app", "email"] },
  { key: "ai_quota", label: "AI quota running low (admins)", defaults: ["in_app", "email"] },
  { key: "inquiry_assigned", label: "New inquiry assigned to me", defaults: ["in_app", "email"] },
  { key: "brief_ready", label: "Research brief ready", defaults: ["in_app"] },
  { key: "proposal_review", label: "Proposal waiting for approval (directors)", defaults: ["in_app", "email"] },
  { key: "proposal_decision", label: "Proposal approved or returned", defaults: ["in_app", "email"] },
  { key: "proposal_sla", label: "Proposal SLA day 3, day 4 and breach", defaults: ["in_app", "email"] },
  { key: "sequence_review", label: "Outreach sequence waiting for approval (directors)", defaults: ["in_app", "email"] },
  { key: "outreach_interested", label: "Outreach reply: interested", defaults: ["in_app", "email", "telegram"] },
  { key: "outreach_reply", label: "Any outreach reply on my sequences", defaults: ["in_app"] },
  { key: "content_review", label: "Content waiting for approval (directors)", defaults: ["in_app"] },
  { key: "test", label: "Test notifications", defaults: ["in_app", "email", "telegram"] },
];
const CHANNELS = ["in_app", "email", "telegram", "slack"];

function NotificationPrefs({ me }: { me: Me }) {
  const qc = useQueryClient();
  const [chatId, setChatId] = useState(me.notification_prefs.telegram_chat_id ?? "");
  const [events, setEvents] = useState<Record<string, string[]>>(
    Object.fromEntries(EVENTS.map((e) => [e.key, me.notification_prefs.events?.[e.key] ?? e.defaults])),
  );
  const save = useMutation({
    mutationFn: () =>
      api("/users/me/notification-prefs", {
        method: "PATCH",
        body: { telegram_chat_id: chatId || null, events },
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["me"] }),
  });
  // ENG-06: sent now, on every channel; each line says whether it worked and why not.
  const testAlert = useMutation({
    mutationFn: () => api<TestAlertResult[]>("/notifications/test-me", { method: "POST" }),
  });
  const toggle = (event: string, channel: string, on: boolean) =>
    setEvents({
      ...events,
      [event]: on ? [...(events[event] ?? []), channel] : (events[event] ?? []).filter((c) => c !== channel),
    });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Notifications</CardTitle>
        <CardDescription>Choose channels per event type.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <Field
          label="Telegram chat id"
          hint="Start a chat with the company bot, then ask your admin for your chat id (or use @userinfobot)."
        >
          <Input value={chatId} onChange={(e) => setChatId(e.target.value)} />
        </Field>
        <table className="text-sm">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th className="py-1 font-medium">Event</th>
              {CHANNELS.map((c) => (
                <th key={c} className="px-2 py-1 font-medium">
                  {c.replace("_", "-")}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {EVENTS.map((e) => (
              <tr key={e.key}>
                <td className="py-1">{e.label}</td>
                {CHANNELS.map((c) => (
                  <td key={c} className="px-2 py-1">
                    <input
                      type="checkbox"
                      aria-label={`${e.label} via ${c}`}
                      checked={(events[e.key] ?? []).includes(c)}
                      onChange={(ev) => toggle(e.key, c, ev.target.checked)}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <ErrorText error={save.error} />
        {save.isSuccess ? <p className="text-sm text-success">Saved.</p> : null}
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => save.mutate()} disabled={save.isPending}>
            Save preferences
          </Button>
          <Button variant="outline" onClick={() => testAlert.mutate()} disabled={testAlert.isPending}>
            Send test alert
          </Button>
        </div>
        <ErrorText error={testAlert.error} />
        {testAlert.data ? (
          <ul className="grid gap-1 text-sm" aria-label="Test alert results" data-testid="test-alert-results">
            {testAlert.data.map((r) => (
              <li key={r.channel} className={r.ok ? "text-success" : "text-destructive"}>
                <strong>{r.channel.replace("_", "-")}:</strong> {r.message}
              </li>
            ))}
            <li className="text-muted-foreground">Save your Telegram chat id first if Telegram says it is missing.</li>
          </ul>
        ) : null}
      </CardContent>
    </Card>
  );
}

function TwoFactor({ me }: { me: Me }) {
  const qc = useQueryClient();
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const done = () => {
    setSetup(null);
    setCode("");
    qc.invalidateQueries({ queryKey: ["me"] });
  };
  const start = useMutation({
    mutationFn: () => api<{ secret: string; otpauth_uri: string }>("/auth/totp/setup", { method: "POST" }),
    onSuccess: setSetup,
  });
  const enable = useMutation({
    mutationFn: () => api("/auth/totp/enable", { method: "POST", body: { code } }),
    onSuccess: done,
  });
  const disable = useMutation({
    mutationFn: () => api("/auth/totp/disable", { method: "POST", body: { code } }),
    onSuccess: done,
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Two-factor authentication
          <Badge variant={me.totp_enabled ? "success" : "secondary"}>{me.totp_enabled ? "on" : "off"}</Badge>
        </CardTitle>
        <CardDescription>Use an authenticator app (Google Authenticator, Aegis, 1Password…).</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {me.totp_enabled ? (
          <>
            <Field label="Current code to switch it off">
              <Input inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} />
            </Field>
            <div>
              <Button variant="outline" onClick={() => disable.mutate()} disabled={!code}>
                Turn off
              </Button>
            </div>
          </>
        ) : setup ? (
          <>
            <p className="text-sm">
              Add this key to your authenticator app, then enter the 6-digit code it shows:
            </p>
            <code className="break-all rounded bg-muted p-2 text-xs">{setup.secret}</code>
            <a className="text-xs text-primary underline" href={setup.otpauth_uri}>
              Open in authenticator app
            </a>
            <Field label="Code">
              <Input inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} />
            </Field>
            <div>
              <Button onClick={() => enable.mutate()} disabled={!code}>
                Turn on
              </Button>
            </div>
          </>
        ) : (
          <div>
            <Button variant="outline" onClick={() => start.mutate()}>
              Set up two-factor
            </Button>
          </div>
        )}
        <ErrorText error={start.error ?? enable.error ?? disable.error} />
      </CardContent>
    </Card>
  );
}

function PasswordChange() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const change = useMutation({
    mutationFn: () =>
      api("/auth/password", { method: "POST", body: { current_password: current, new_password: next } }),
    onSuccess: () => {
      setCurrent("");
      setNext("");
    },
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Password</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            change.mutate();
          }}
        >
          <Field label="Current password">
            <Input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
          </Field>
          <Field label="New password" hint="At least 12 characters.">
            <Input type="password" autoComplete="new-password" minLength={12} value={next} onChange={(e) => setNext(e.target.value)} />
          </Field>
          <ErrorText error={change.error} />
          {change.isSuccess ? <p className="text-sm text-success">Password changed.</p> : null}
          <div>
            <Button type="submit" disabled={!current || next.length < 12}>
              Change password
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function BookingLink({ me }: { me: Me }) {
  const qc = useQueryClient();
  const [url, setUrl] = useState(me.booking_url ?? "");
  const save = useMutation({
    mutationFn: () => api("/users/me/booking-link", { method: "PATCH", body: { booking_url: url || null } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["me"] }),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Booking link</CardTitle>
        <CardDescription>
          Put in the reply drafts for your inquiries so clients can pick a call time, e.g. a free Cal.com page. Leave empty to propose times
          yourself.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Booking page">
            <Input type="url" pattern="https://.*" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://cal.com/your-name" />
          </Field>
          <ErrorText error={save.error} />
          <div className="flex items-center justify-end gap-2">
            {save.isSuccess ? <Badge variant="success">Saved</Badge> : null}
            <Button type="submit" disabled={save.isPending}>
              Save
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export default function ProfilePage() {
  const { data: me } = useMe();
  if (!me) return <Loading />;
  return (
    <>
      <PageHeader
        title={me.name}
        description={`${me.email} · ${me.roles.map(roleLabel).join(", ") || "no roles"}`}
      />
      <div className="grid gap-6 lg:grid-cols-2">
        <NotificationPrefs me={me} />
        <div className="grid content-start gap-6">
          <BookingLink me={me} />
          <TwoFactor me={me} />
          <PasswordChange />
        </div>
      </div>
    </>
  );
}
