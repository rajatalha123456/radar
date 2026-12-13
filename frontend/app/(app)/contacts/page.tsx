"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Plus, Upload } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ExportButton } from "@/components/export-button";
import { ContactForm } from "@/components/contact-form";
import { ImportForm } from "@/components/import-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Empty, ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { BUYING_ROLES, CONSENT, type Contact } from "@/lib/accounts";
import { api, type Page } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can } from "@/lib/permissions";
import { humanize } from "@/lib/tenders";

const PAGE_SIZE = 50;

// Contacts (AM-03, AM-10): list, add and CSV import. Every contact records where its data came from.
export default function ContactsPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const canWrite = can(me, "accounts", "W");
  const [filters, setFilters] = useState({ q: "", buying_role: "", consent_status: "" });
  const [page, setPage] = useState(1);
  const [dialog, setDialog] = useState<"new" | "import" | null>(null);
  const contacts = useQuery({
    queryKey: ["contacts", filters, page],
    queryFn: () => api<Page<Contact>>("/contacts", { query: { ...filters, page, page_size: PAGE_SIZE, sort: "name" } }),
    placeholderData: (prev) => prev,
  });
  const set = (patch: Partial<typeof filters>) => {
    setFilters({ ...filters, ...patch });
    setPage(1);
  };
  const refresh = () => {
    setDialog(null);
    qc.invalidateQueries({ queryKey: ["contacts"] });
  };
  const total = contacts.data?.total ?? 0;
  return (
    <>
      <PageHeader
        title="Contacts"
        description="People at client and prospect organisations."
        actions={
          <div className="flex gap-2">
            <ExportButton entity="contacts" query={{ q: filters.q, status: filters.consent_status }} />
            <Button variant="outline" asChild>
              <Link href="/accounts/duplicates">
                <Copy /> Duplicates
              </Link>
            </Button>
            {canWrite ? (
              <>
                <Button variant="outline" onClick={() => setDialog("import")}>
                  <Upload /> Import CSV
                </Button>
                <Button onClick={() => setDialog("new")}>
                  <Plus /> Add contact
                </Button>
              </>
            ) : null}
          </div>
        }
      />
      <Card className="mb-4">
        <CardContent className="grid gap-3 pt-5 md:grid-cols-3">
          <Input value={filters.q} onChange={(e) => set({ q: e.target.value })} placeholder="Search name, e-mail, designation…" aria-label="Search contacts" dir="auto" />
          <Select value={filters.buying_role} onChange={(e) => set({ buying_role: e.target.value })} aria-label="Role in buying">
            <option value="">All buying roles</option>
            {BUYING_ROLES.map((r) => (
              <option key={r} value={r}>
                {humanize(r)}
              </option>
            ))}
          </Select>
          <Select value={filters.consent_status} onChange={(e) => set({ consent_status: e.target.value })} aria-label="Consent">
            <option value="">Any consent</option>
            {CONSENT.map((c) => (
              <option key={c} value={c}>
                {humanize(c)}
              </option>
            ))}
          </Select>
        </CardContent>
      </Card>
      <ErrorText error={contacts.error} />
      <Card>
        <CardContent className="pt-5">
          {contacts.isLoading ? (
            <Loading />
          ) : contacts.data?.items.length ? (
            <>
              <Table>
                <THead>
                  <TR className="hover:bg-transparent">
                    <TH>Name</TH>
                    <TH>Account</TH>
                    <TH>Designation</TH>
                    <TH>Role</TH>
                    <TH>E-mail</TH>
                    <TH>Phone</TH>
                    <TH>Consent</TH>
                    <TH>Source</TH>
                  </TR>
                </THead>
                <TBody>
                  {contacts.data.items.map((c) => (
                    <TR key={c.id}>
                      <TD className="font-medium" dir="auto">
                        {c.name} {c.do_not_contact ? <Badge variant="destructive">Do not contact</Badge> : null}
                      </TD>
                      <TD>
                        {c.account_id ? (
                          <Link href={`/accounts/${c.account_id}`} className="hover:underline" dir="auto">
                            {c.account_name}
                          </Link>
                        ) : (
                          "—"
                        )}
                      </TD>
                      <TD dir="auto">{c.designation ?? "—"}</TD>
                      <TD>{c.buying_role ? humanize(c.buying_role) : "—"}</TD>
                      <TD>{c.email ?? "—"}</TD>
                      <TD>{c.phone ?? "—"}</TD>
                      <TD>{humanize(c.consent_status)}</TD>
                      <TD className="text-xs text-muted-foreground">{c.data_source}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
              {total > PAGE_SIZE ? (
                <div className="mt-4 flex items-center justify-between text-sm">
                  <span>
                    Page {page} of {Math.ceil(total / PAGE_SIZE)} · {total} contacts
                  </span>
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>
                      Previous
                    </Button>
                    <Button size="sm" variant="outline" disabled={page * PAGE_SIZE >= total} onClick={() => setPage(page + 1)}>
                      Next
                    </Button>
                  </div>
                </div>
              ) : null}
            </>
          ) : (
            <Empty>No contacts yet. Add one or import a CSV.</Empty>
          )}
        </CardContent>
      </Card>
      <Dialog open={dialog === "new"} onClose={() => setDialog(null)} title="Add a contact" className="max-w-2xl">
        {dialog === "new" ? <ContactForm onDone={refresh} /> : null}
      </Dialog>
      <Dialog open={dialog === "import"} onClose={() => setDialog(null)} title="Import contacts from CSV" className="max-w-2xl">
        {dialog === "import" ? (
          <ImportForm
            path="/contacts/import"
            columns="name, account, designation, buying_role, email, phone, data_source, consent_status"
            onDone={() => qc.invalidateQueries({ queryKey: ["contacts"] })}
          />
        ) : null}
      </Dialog>
    </>
  );
}
