"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Copy, Plus, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ExportButton } from "@/components/export-button";
import { DataTable } from "@/components/data-table";
import { ImportForm } from "@/components/import-dialog";
import { AccountTypeSelect, SectorBadges, SectorPicker, SectorSelect } from "@/components/sector-picker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/input";
import { type Account, warmthVariant } from "@/lib/accounts";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { humanize } from "@/lib/tenders";

const columns: ColumnDef<Account, unknown>[] = [
  {
    accessorKey: "name",
    header: "Name",
    cell: ({ row }) => (
      <Link href={`/accounts/${row.original.id}`} className="font-medium hover:underline" dir="auto">
        {row.original.name}
      </Link>
    ),
  },
  { accessorKey: "type_name", header: "Type" },
  { id: "sectors", accessorFn: (r) => r.sectors.join(", "), header: "Sectors", cell: ({ row }) => <SectorBadges slugs={row.original.sectors} /> },
  { accessorKey: "city", header: "City", cell: ({ getValue }) => (getValue() as string | null) ?? "—" },
  {
    accessorKey: "warmth_score",
    header: "Warmth",
    cell: ({ getValue }) => {
      const v = getValue() as number | null;
      return <Badge variant={warmthVariant(v)}>{v ?? "—"}</Badge>;
    },
  },
  { accessorKey: "open_opportunities", header: "Open deals" },
  { accessorKey: "contact_count", header: "Contacts" },
  { accessorKey: "status", header: "Status", cell: ({ getValue }) => humanize(String(getValue())) },
];

function AccountForm({ onDone }: { onDone: (a: Account) => void }) {
  const [v, setV] = useState({ name: "", type: "other", city: "", website: "", regulator: "", tier: "", sectors: [] as string[] });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const create = useMutation({
    mutationFn: () =>
      api<Account>("/accounts", {
        method: "POST",
        body: {
          name: v.name,
          type: v.type,
          city: v.city || null,
          website: v.website || null,
          regulator: v.regulator || null,
          tier: v.tier || null,
          sectors: v.sectors,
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
      <Field label="Name">
        <Input required minLength={2} value={v.name} onChange={(e) => set({ name: e.target.value })} dir="auto" />
      </Field>
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Account type">
          <AccountTypeSelect value={v.type} onChange={(type) => set({ type })} />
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
          <Input value={v.regulator} onChange={(e) => set({ regulator: e.target.value })} placeholder="e.g. SBP, DRAP, PTA" />
        </Field>
      </div>
      <Field label="Website">
        <Input type="url" value={v.website} onChange={(e) => set({ website: e.target.value })} />
      </Field>
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Sectors</span>
        <SectorPicker value={v.sectors} onChange={(sectors) => set({ sectors })} />
      </div>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Add account
        </Button>
      </div>
    </form>
  );
}

// Account Map (AM-01, AM-02, AM-07): organisations NovuLabs could sell to.
export default function AccountsPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "accounts", "W");
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [sector, setSector] = useState("");
  const [sort, setSort] = useState("name");
  const [dialog, setDialog] = useState<"new" | "import" | null>(null);
  const accounts = useQuery({
    queryKey: ["accounts", q, type, sector, sort],
    queryFn: () => api<Page<Account>>("/accounts", { query: { q, type, sector, sort, page_size: 100 } }),
    placeholderData: (prev) => prev,
  });
  return (
    <>
      <PageHeader
        title="Accounts"
        description="Organisations NovuLabs could sell to. Procuring agencies are added from tenders automatically."
        actions={
          <>
            <ExportButton entity="accounts" query={{ q }} />
            <Button variant="outline" onClick={() => router.push("/accounts/duplicates")}>
              <Copy /> Duplicates
            </Button>
            {canWrite ? (
              <>
                <Button variant="outline" onClick={() => setDialog("import")}>
                  <Upload /> Import CSV
                </Button>
                <Button onClick={() => setDialog("new")}>
                  <Plus /> Add account
                </Button>
              </>
            ) : null}
          </>
        }
      />
      <Card>
        <CardContent className="grid gap-3 pt-5">
          <div className="grid gap-3 md:grid-cols-[2fr_1fr_1fr_1fr]">
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, city or website…" dir="auto" aria-label="Search accounts" />
            <AccountTypeSelect value={type} onChange={setType} allowAll aria-label="Account type" />
            <SectorSelect value={sector} onChange={setSector} aria-label="Sector" />
            <Select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort">
              <option value="name">Name A-Z</option>
              <option value="warmth">Warmest first</option>
              <option value="-created_at">Newest first</option>
            </Select>
          </div>
          {accounts.isLoading ? <Loading /> : <DataTable data={accounts.data?.items ?? []} columns={columns} empty="No accounts match." />}
          <ErrorText error={accounts.error} />
          {accounts.data && accounts.data.total > accounts.data.items.length ? (
            <p className="text-xs text-muted-foreground">
              Showing {accounts.data.items.length} of {accounts.data.total}. Search or filter to narrow the list.
            </p>
          ) : null}
        </CardContent>
      </Card>
      <Dialog open={dialog === "new"} onClose={() => setDialog(null)} title="Add an account" className="max-w-2xl">
        {dialog === "new" ? (
          <AccountForm
            onDone={(a) => {
              qc.invalidateQueries({ queryKey: ["accounts"] });
              router.push(`/accounts/${a.id}`);
            }}
          />
        ) : null}
      </Dialog>
      <Dialog open={dialog === "import"} onClose={() => setDialog(null)} title="Import accounts from CSV" className="max-w-2xl">
        {dialog === "import" ? (
          <ImportForm
            path="/accounts/import"
            columns="name, type, city, website, regulator, tier, sectors, owner (e-mail), notes"
            onDone={() => qc.invalidateQueries({ queryKey: ["accounts"] })}
          />
        ) : null}
      </Dialog>
    </>
  );
}
