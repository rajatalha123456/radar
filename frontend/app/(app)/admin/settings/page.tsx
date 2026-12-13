"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { api, type Notification, type Page, type User } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";

type SettingsResponse = {
  values: Record<string, Record<string, unknown>>;
  secrets_configured: Record<string, boolean>;
};

function JsonSection({
  name,
  value,
  canWrite,
  onSave,
  pending,
}: {
  name: string;
  value: unknown;
  canWrite: boolean;
  onSave: (key: string, value: unknown) => void;
  pending: boolean;
}) {
  const [text, setText] = useState(JSON.stringify(value, null, 2));
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="grid gap-2">
      <Textarea
        className="font-mono text-xs"
        rows={Math.min(24, text.split("\n").length + 1)}
        value={text}
        readOnly={!canWrite}
        onChange={(e) => setText(e.target.value)}
      />
      {error ? <p className="text-sm text-destructive">{error}</p> : null}
      {canWrite ? (
        <div className="flex justify-end">
          <Button
            size="sm"
            disabled={pending}
            onClick={() => {
              try {
                onSave(name, JSON.parse(text));
                setError(null);
              } catch {
                setError("Not valid JSON");
              }
            }}
          >
            Save {name.replace(/_/g, " ")}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function TestNotification() {
  const users = useQuery({ queryKey: ["users"], queryFn: () => api<Page<User>>("/users", { query: { page_size: 100 } }) });
  const [userId, setUserId] = useState("");
  const [channels, setChannels] = useState<string[]>(["in_app", "email", "telegram"]);
  const send = useMutation({
    mutationFn: () =>
      api<Notification[]>("/notifications/test", { method: "POST", body: { user_id: userId, channels } }),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Send a test notification</CardTitle>
        <CardDescription>
          Checks that email, Telegram and Slack reach a user. Telegram needs the user&apos;s chat id in their profile.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <Field label="User">
          <Select value={userId} onChange={(e) => setUserId(e.target.value)}>
            <option value="">Choose…</option>
            {users.data?.items.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name} ({u.email})
              </option>
            ))}
          </Select>
        </Field>
        <div className="flex flex-wrap gap-4">
          {["in_app", "email", "telegram", "slack"].map((c) => (
            <label key={c} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={channels.includes(c)}
                onChange={(e) => setChannels(e.target.checked ? [...channels, c] : channels.filter((x) => x !== c))}
              />
              {c.replace("_", "-")}
            </label>
          ))}
        </div>
        <ErrorText error={send.error} />
        {send.data ? (
          <p className="text-sm">Queued: {send.data.map((n) => `${n.channel} (${n.status})`).join(", ")}. Delivery status appears in the user&apos;s notifications.</p>
        ) : null}
        <div>
          <Button onClick={() => send.mutate()} disabled={!userId || send.isPending}>
            Send test
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

export default function SettingsPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "settings", "W");
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api<SettingsResponse>("/settings") });
  const save = useMutation({
    mutationFn: ({ key, value }: { key: string; value: unknown }) =>
      api<SettingsResponse>("/settings", { method: "PATCH", body: { [key]: value } }),
    onSuccess: (data) => qc.setQueryData(["settings"], data),
  });

  if (settings.isLoading) return <Loading />;
  if (!settings.data) return <ErrorText error={settings.error} />;
  const { values, secrets_configured } = settings.data;

  return (
    <>
      <PageHeader
        title="Settings"
        description="Company profile, thresholds, schedules, notification channels and AI models. Schedule changes apply after the beat service restarts."
      />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="grid gap-6 lg:col-span-2">
          {Object.entries(values).map(([key, value]) => (
            <Card key={key}>
              <CardHeader>
                <CardTitle className="capitalize">{key.replace(/_/g, " ")}</CardTitle>
              </CardHeader>
              <CardContent>
                <JsonSection
                  key={JSON.stringify(value)}
                  name={key}
                  value={value}
                  canWrite={canWrite}
                  pending={save.isPending}
                  onSave={(k, v) => save.mutate({ key: k, value: v })}
                />
              </CardContent>
            </Card>
          ))}
          <ErrorText error={save.error} />
        </div>
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Secrets</CardTitle>
              <CardDescription>
                Set only as environment variables in <code>.env</code>, never in the database.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-2 text-sm">
              {Object.entries(secrets_configured).map(([name, ok]) => (
                <div key={name} className="flex items-center justify-between">
                  <code className="text-xs">{name}</code>
                  <Badge variant={ok ? "success" : "secondary"}>{ok ? "set" : "not set"}</Badge>
                </div>
              ))}
            </CardContent>
          </Card>
          {canWrite ? <TestNotification /> : null}
          <Card>
            <CardHeader>
              <CardTitle>Change a threshold quickly</CardTitle>
            </CardHeader>
            <CardContent>
              <QuickThreshold
                current={Number(values.thresholds?.tender_alert_score ?? 70)}
                disabled={!canWrite}
                onSave={(n) => save.mutate({ key: "thresholds", value: { tender_alert_score: n } })}
              />
            </CardContent>
          </Card>
        </div>
      </div>
    </>
  );
}

function QuickThreshold({ current, disabled, onSave }: { current: number; disabled: boolean; onSave: (n: number) => void }) {
  const [value, setValue] = useState(String(current));
  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(Number(value));
      }}
    >
      <Field label="Tender alert score (0–100)">
        <Input type="number" min={0} max={100} value={value} disabled={disabled} onChange={(e) => setValue(e.target.value)} />
      </Field>
      <Button type="submit" variant="outline" disabled={disabled}>
        Save
      </Button>
    </form>
  );
}
