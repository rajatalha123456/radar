"use client";

import { Check } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/input";
import { type SectorTag, TAG_SOURCE_LABEL, toggle, useAccountTypes, useSectors } from "@/lib/sectors";
import { cn } from "@/lib/utils";

/** Multi-select of sectors from the database (SEC-04): one toggle button per sector. */
export function SectorPicker({
  value,
  onChange,
  label = "Sectors",
}: {
  value: string[];
  onChange: (next: string[]) => void;
  label?: string;
}) {
  const sectors = useSectors(true);
  const list = sectors.data ?? [];
  // Keep inactive sectors that are already selected visible so they can be removed.
  const extra = value.filter((v) => !list.some((s) => s.slug === v));
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1.5">
      {[...list.map((s) => ({ slug: s.slug, name: s.name })), ...extra.map((slug) => ({ slug, name: slug }))].map((s) => {
        const on = value.includes(s.slug);
        return (
          <button
            key={s.slug}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(toggle(value, s.slug))}
            className={cn(
              "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs transition-colors",
              on ? "border-primary bg-primary/10 text-primary" : "border-border text-muted-foreground hover:bg-muted",
            )}
          >
            {on ? <Check className="size-3" /> : null}
            {s.name}
          </button>
        );
      })}
      {sectors.isLoading ? <span className="text-xs text-muted-foreground">Loading sectors…</span> : null}
    </div>
  );
}

/** Multi-select of account types from the database (SEC-03). */
export function AccountTypePicker({
  value,
  onChange,
  label = "Account types",
}: {
  value: string[];
  onChange: (next: string[]) => void;
  label?: string;
}) {
  const types = useAccountTypes(true);
  return (
    <div role="group" aria-label={label} className="flex max-h-40 flex-wrap gap-1.5 overflow-y-auto">
      {(types.data ?? []).map((t) => {
        const on = value.includes(t.slug);
        return (
          <button
            key={t.slug}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(toggle(value, t.slug))}
            className={cn(
              "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs transition-colors",
              on ? "border-primary bg-primary/10 text-primary" : "border-border text-muted-foreground hover:bg-muted",
            )}
          >
            {on ? <Check className="size-3" /> : null}
            {t.name}
          </button>
        );
      })}
    </div>
  );
}

/** One account type (a <select>), e.g. for an account. */
export function AccountTypeSelect({
  value,
  onChange,
  allowAll = false,
  ...props
}: {
  value: string;
  onChange: (slug: string) => void;
  allowAll?: boolean;
} & Omit<React.ComponentProps<"select">, "value" | "onChange">) {
  const types = useAccountTypes();
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value)} {...props}>
      {allowAll ? <option value="">All types</option> : null}
      {(types.data ?? [])
        .filter((t) => t.is_active || t.slug === value)
        .map((t) => (
          <option key={t.slug} value={t.slug}>
            {t.name}
          </option>
        ))}
    </Select>
  );
}

/** Sector filter <select> for list pages. */
export function SectorSelect({
  value,
  onChange,
  ...props
}: { value: string; onChange: (slug: string) => void } & Omit<React.ComponentProps<"select">, "value" | "onChange">) {
  const sectors = useSectors();
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value)} {...props}>
      <option value="">All sectors</option>
      {(sectors.data ?? []).map((s) => (
        <option key={s.slug} value={s.slug}>
          {s.name}
        </option>
      ))}
    </Select>
  );
}

/** Sector names as badges; with tags, shows how each was set (AI, keyword, source, person). */
export function SectorBadges({ slugs, tags }: { slugs?: string[]; tags?: SectorTag[] }) {
  const sectors = useSectors();
  const names = new Map((sectors.data ?? []).map((s) => [s.slug, s.name]));
  if (tags) {
    if (!tags.length) return <span className="text-muted-foreground">—</span>;
    return (
      <span className="flex flex-wrap gap-1">
        {tags.map((t) => (
          <Badge key={t.slug} variant={t.source === "ai" ? "ai" : "secondary"} title={TAG_SOURCE_LABEL[t.source]}>
            {t.name}
            {t.source !== "user" ? <span className="ml-1 opacity-70">({TAG_SOURCE_LABEL[t.source]})</span> : null}
          </Badge>
        ))}
      </span>
    );
  }
  if (!slugs?.length) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {slugs.map((s) => (
        <Badge key={s} variant="secondary">
          {names.get(s) ?? s}
        </Badge>
      ))}
    </span>
  );
}
