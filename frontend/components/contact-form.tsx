"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { ErrorText } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/input";
import { type Account, BUYING_ROLES, CONSENT, type Contact } from "@/lib/accounts";
import { api, type Page } from "@/lib/api";
import { humanize } from "@/lib/tenders";

/** New contact (AM-03). Without accountId the user picks the account. */
export function ContactForm({ accountId, onDone }: { accountId?: string; onDone: () => void }) {
  const [account, setAccount] = useState("");
  const accounts = useQuery({
    queryKey: ["accounts", "picker"],
    queryFn: () => api<Page<Account>>("/accounts", { query: { page_size: 100, sort: "name" } }),
    enabled: !accountId,
  });
  const [v, setV] = useState({
    name: "",
    designation: "",
    buying_role: "",
    email: "",
    phone: "",
    data_source: "",
    consent_status: "unknown",
  });
  const set = (patch: Partial<typeof v>) => setV({ ...v, ...patch });
  const create = useMutation({
    mutationFn: () =>
      api<Contact>("/contacts", {
        method: "POST",
        body: {
          account_id: accountId ?? (account || null),
          name: v.name,
          designation: v.designation || null,
          buying_role: v.buying_role || null,
          email: v.email || null,
          phone: v.phone || null,
          data_source: v.data_source,
          consent_status: v.consent_status,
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
      {accountId ? null : (
        <Field label="Account">
          <Select value={account} onChange={(e) => setAccount(e.target.value)}>
            <option value="">No account yet</option>
            {accounts.data?.items.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <Field label="Name">
          <Input required minLength={2} value={v.name} onChange={(e) => set({ name: e.target.value })} dir="auto" />
        </Field>
        <Field label="Designation">
          <Input value={v.designation} onChange={(e) => set({ designation: e.target.value })} />
        </Field>
        <Field label="Role in buying">
          <Select value={v.buying_role} onChange={(e) => set({ buying_role: e.target.value })}>
            <option value="">—</option>
            {BUYING_ROLES.map((r) => (
              <option key={r} value={r}>
                {humanize(r)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Consent">
          <Select value={v.consent_status} onChange={(e) => set({ consent_status: e.target.value })}>
            {CONSENT.map((c) => (
              <option key={c} value={c}>
                {humanize(c)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="E-mail">
          <Input type="email" value={v.email} onChange={(e) => set({ email: e.target.value })} />
        </Field>
        <Field label="Phone">
          <Input value={v.phone} onChange={(e) => set({ phone: e.target.value })} />
        </Field>
      </div>
      <Field label="Source of the data" hint="Required (NFR-04), e.g. business card, website, event list.">
        <Input required minLength={2} value={v.data_source} onChange={(e) => set({ data_source: e.target.value })} />
      </Field>
      <ErrorText error={create.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending}>
          Add contact
        </Button>
      </div>
    </form>
  );
}
