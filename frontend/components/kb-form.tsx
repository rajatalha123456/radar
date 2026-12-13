"use client";

import { useState } from "react";

import { SectorPicker } from "@/components/sector-picker";
import { Button } from "@/components/ui/button";
import { ErrorText } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import type { KBItem } from "@/lib/api";
import { KB_TYPES, splitList } from "@/lib/utils";

export type KBFormValues = {
  type: string;
  title: string;
  body: string;
  sectors: string[];
  technologies: string[];
  keywords: string[];
  is_nda: boolean;
  issue_date: string | null;
  expiry_date: string | null;
  attributes: Record<string, unknown>;
};

// Type-specific fields stored in `attributes` (KB-02 products, KB-03 case studies).
const ATTRIBUTE_FIELDS: Record<string, { key: string; label: string }[]> = {
  product: [
    { key: "icp", label: "Target customers (ICP)" },
    { key: "pricing_notes", label: "Pricing notes" },
    { key: "demo_link", label: "Demo link" },
  ],
  case_study: [
    { key: "problem", label: "Problem" },
    { key: "solution", label: "Solution" },
    { key: "results", label: "Results" },
  ],
};

export function KBForm({
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
}: {
  initial?: KBItem;
  submitLabel: string;
  pending: boolean;
  error: unknown;
  onSubmit: (values: KBFormValues) => void;
}) {
  const [type, setType] = useState(initial?.type ?? "capability");
  const [title, setTitle] = useState(initial?.title ?? "");
  const [body, setBody] = useState(initial?.body ?? "");
  const [sectors, setSectors] = useState<string[]>(initial?.sectors ?? []);
  const [technologies, setTechnologies] = useState(initial?.technologies.join(", ") ?? "");
  const [keywords, setKeywords] = useState(initial?.keywords.join(", ") ?? "");
  const [isNda, setIsNda] = useState(initial?.is_nda ?? false);
  const [issueDate, setIssueDate] = useState(initial?.issue_date ?? "");
  const [expiryDate, setExpiryDate] = useState(initial?.expiry_date ?? "");
  const [attributes, setAttributes] = useState<Record<string, unknown>>(initial?.attributes ?? {});

  const extra = ATTRIBUTE_FIELDS[type] ?? [];
  const showDates = type === "company_doc" || type === "cv";

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({
          type,
          title,
          body,
          sectors,
          technologies: splitList(technologies),
          keywords: splitList(keywords),
          is_nda: isNda,
          issue_date: issueDate || null,
          expiry_date: expiryDate || null,
          attributes,
        });
      }}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Type">
          <Select value={type} onChange={(e) => setType(e.target.value)}>
            {KB_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Title">
          <Input required value={title} onChange={(e) => setTitle(e.target.value)} dir="auto" />
        </Field>
      </div>
      <Field label="Description">
        <Textarea rows={6} value={body} onChange={(e) => setBody(e.target.value)} />
      </Field>
      {extra.map((f) => (
        <Field key={f.key} label={f.label}>
          <Input
            value={String(attributes[f.key] ?? "")}
            onChange={(e) => setAttributes({ ...attributes, [f.key]: e.target.value || null })}
          />
        </Field>
      ))}
      <div className="grid gap-1.5">
        <span className="text-sm font-medium">Sectors</span>
        <SectorPicker value={sectors} onChange={setSectors} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Technologies" hint="Comma separated">
          <Input value={technologies} onChange={(e) => setTechnologies(e.target.value)} />
        </Field>
        <Field label="Keywords" hint="Comma separated">
          <Input value={keywords} onChange={(e) => setKeywords(e.target.value)} />
        </Field>
      </div>
      {showDates ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Issue date">
            <Input type="date" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} />
          </Field>
          <Field label="Expiry date" hint="An alert is sent 30 days before expiry.">
            <Input type="date" value={expiryDate} onChange={(e) => setExpiryDate(e.target.value)} />
          </Field>
        </div>
      ) : null}
      {type === "case_study" ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={isNda} onChange={(e) => setIsNda(e.target.checked)} />
          NDA: client name hidden (never written into outbound text)
        </label>
      ) : null}
      <ErrorText error={error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={pending}>
          {pending ? "Saving…" : submitLabel}
        </Button>
      </div>
    </form>
  );
}
