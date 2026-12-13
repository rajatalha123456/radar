"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, X } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { personName } from "@/lib/accounts";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { usePeople } from "@/lib/people";
import { can } from "@/lib/permissions";
import { type AccountType, parseKeywords, type Sector, useAccountTypes, useSectors } from "@/lib/sectors";

function SectorForm({ sector, onDone }: { sector?: Sector; onDone: () => void }) {
  const [v, setV] = useState({
    name: sector?.name ?? "",
    description: sector?.description ?? "",
    keywords: (sector?.keywords ?? []).join(", "),
    is_active: sector?.is_active ?? true,
  });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const save = useMutation({
    mutationFn: () => {
      const body = { name: v.name, description: v.description || null, keywords: parseKeywords(v.keywords), is_active: v.is_active };
      return sector ? api(`/sectors/${sector.id}`, { method: "PATCH", body }) : api("/sectors", { method: "POST", body });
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
      <Field label="Name" hint={sector ? `Slug: ${sector.slug} (fixed, so old tags keep working)` : "The slug is made from the name and never changes."}>
        <Input required minLength={2} value={v.name} onChange={(e) => set({ name: e.target.value })} />
      </Field>
      <Field label="Description" hint="Shown to the AI so it knows what belongs in this sector.">
        <Input value={v.description} onChange={(e) => set({ description: e.target.value })} />
      </Field>
      <Field label="Keywords" hint="Comma or new line separated. A tender or notice that mentions one is tagged with this sector.">
        <Textarea rows={4} value={v.keywords} onChange={(e) => set({ keywords: e.target.value })} />
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={v.is_active} onChange={(e) => set({ is_active: e.target.checked })} />
        Active (inactive sectors stay on old records but are not offered for new ones)
      </label>
      <ErrorText error={save.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          {sector ? "Save" : "Add sector"}
        </Button>
      </div>
    </form>
  );
}

function Owners({ sector, onChanged }: { sector: Sector; onChanged: () => void }) {
  const people = usePeople();
  const [pick, setPick] = useState("");
  const add = useMutation({
    mutationFn: (user_id: string) => api(`/sectors/${sector.id}/owners`, { method: "POST", body: { user_id } }),
    onSuccess: () => {
      setPick("");
      onChanged();
    },
  });
  const remove = useMutation({
    mutationFn: (user_id: string) => api(`/sectors/${sector.id}/owners/${user_id}`, { method: "DELETE" }),
    onSuccess: onChanged,
  });
  const free = (people.data ?? []).filter((p) => !sector.owner_ids.includes(p.id));
  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap gap-1">
        {sector.owner_ids.length ? (
          sector.owner_ids.map((id) => (
            <Badge key={id} variant="secondary" className="gap-1">
              {personName(id, people.data)}
              <button type="button" aria-label={`Remove owner ${personName(id, people.data)}`} onClick={() => remove.mutate(id)}>
                <X className="size-3" />
              </button>
            </Badge>
          ))
        ) : (
          <span className="text-xs text-muted-foreground">No owner: alerts go to Directors and BD Executives.</span>
        )}
      </div>
      <div className="flex gap-2">
        <Select value={pick} onChange={(e) => setPick(e.target.value)} aria-label={`Add owner to ${sector.name}`} className="h-8 text-xs">
          <option value="">Add owner…</option>
          {free.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
        <Button size="sm" variant="outline" disabled={!pick || add.isPending} onClick={() => add.mutate(pick)}>
          Add
        </Button>
      </div>
      <ErrorText error={add.error ?? remove.error} />
    </div>
  );
}

function TypeForm({ type, onDone }: { type?: AccountType; onDone: () => void }) {
  const [name, setName] = useState(type?.name ?? "");
  const [active, setActive] = useState(type?.is_active ?? true);
  const save = useMutation({
    mutationFn: () =>
      type
        ? api(`/account-types/${type.id}`, { method: "PATCH", body: { name, is_active: active } })
        : api("/account-types", { method: "POST", body: { name, is_active: active } }),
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
      <Field label="Name" hint={type ? `Slug: ${type.slug} (fixed)` : "For example: Insurance company, Hospital, University."}>
        <Input required minLength={2} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
        Active
      </label>
      <ErrorText error={save.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          {type ? "Save" : "Add account type"}
        </Button>
      </div>
    </form>
  );
}

// Sectors and account types (SEC-01..SEC-03): editable lists the AI, alerts and filters all read.
export default function SectorsAdminPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "settings", "W");
  const sectors = useSectors();
  const types = useAccountTypes();
  const [dialog, setDialog] = useState<{ kind: "sector"; item?: Sector } | { kind: "type"; item?: AccountType } | null>(null);
  const refresh = () => {
    setDialog(null);
    qc.invalidateQueries({ queryKey: ["sectors"] });
    qc.invalidateQueries({ queryKey: ["account-types"] });
  };
  return (
    <>
      <PageHeader title="Sectors and account types" description="Changes apply at once to AI prompts, keyword tagging, alerts and filters. No code change needed." />
      <div className="grid gap-4">
        <Card>
          <CardHeader className="flex-row items-center justify-between gap-2">
            <div>
              <CardTitle>Sectors</CardTitle>
              <CardDescription>Owners get the alerts for their sector&apos;s tenders and notices.</CardDescription>
            </div>
            {canWrite ? (
              <Button onClick={() => setDialog({ kind: "sector" })}>
                <Plus /> Add sector
              </Button>
            ) : null}
          </CardHeader>
          <CardContent>
            <ErrorText error={sectors.error} />
            {sectors.isLoading ? (
              <Loading />
            ) : sectors.data?.length ? (
              <Table>
                <THead>
                  <TR className="hover:bg-transparent">
                    <TH>Sector</TH>
                    <TH>Keywords</TH>
                    <TH>Owners</TH>
                    <TH />
                  </TR>
                </THead>
                <TBody>
                  {sectors.data.map((s) => (
                    <TR key={s.id} data-testid="sector-row">
                      <TD className="align-top">
                        <p className="font-medium">
                          {s.name} {s.is_active ? null : <Badge variant="outline">Inactive</Badge>}
                        </p>
                        <p className="text-xs text-muted-foreground">{s.slug}</p>
                      </TD>
                      <TD className="max-w-sm align-top text-xs">{s.keywords.length ? s.keywords.join(", ") : "—"}</TD>
                      <TD className="align-top">{canWrite ? <Owners sector={s} onChanged={refresh} /> : s.owner_ids.length}</TD>
                      <TD className="align-top">
                        {canWrite ? (
                          <Button size="icon" variant="ghost" aria-label={`Edit ${s.name}`} onClick={() => setDialog({ kind: "sector", item: s })}>
                            <Pencil />
                          </Button>
                        ) : null}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            ) : (
              <Empty>No sectors.</Empty>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex-row items-center justify-between gap-2">
            <div>
              <CardTitle>Account types</CardTitle>
              <CardDescription>The kinds of organisation an account can be. Regulatory notices are matched to accounts by type.</CardDescription>
            </div>
            {canWrite ? (
              <Button onClick={() => setDialog({ kind: "type" })}>
                <Plus /> Add account type
              </Button>
            ) : null}
          </CardHeader>
          <CardContent>
            <ErrorText error={types.error} />
            {types.isLoading ? (
              <Loading />
            ) : (
              <Table>
                <THead>
                  <TR className="hover:bg-transparent">
                    <TH>Account type</TH>
                    <TH>Slug</TH>
                    <TH>Accounts</TH>
                    <TH />
                  </TR>
                </THead>
                <TBody>
                  {types.data?.map((t) => (
                    <TR key={t.id} data-testid="account-type-row">
                      <TD className="font-medium">
                        {t.name} {t.is_active ? null : <Badge variant="outline">Inactive</Badge>}
                      </TD>
                      <TD className="text-xs text-muted-foreground">{t.slug}</TD>
                      <TD>{t.account_count}</TD>
                      <TD>
                        {canWrite ? (
                          <Button size="icon" variant="ghost" aria-label={`Edit ${t.name}`} onClick={() => setDialog({ kind: "type", item: t })}>
                            <Pencil />
                          </Button>
                        ) : null}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>
      <Dialog open={dialog?.kind === "sector"} onClose={() => setDialog(null)} title={dialog?.item ? "Edit sector" : "Add a sector"} className="max-w-xl">
        {dialog?.kind === "sector" ? <SectorForm sector={dialog.item} onDone={refresh} /> : null}
      </Dialog>
      <Dialog open={dialog?.kind === "type"} onClose={() => setDialog(null)} title={dialog?.item ? "Edit account type" : "Add an account type"}>
        {dialog?.kind === "type" ? <TypeForm type={dialog.item} onDone={refresh} /> : null}
      </Dialog>
    </>
  );
}
