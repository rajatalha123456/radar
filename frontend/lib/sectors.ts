// Sector configuration (SEC-01..SEC-04): sectors and account types come from the database.

import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";

export type Sector = {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  keywords: string[];
  is_active: boolean;
  owner_ids: string[];
};

export type AccountType = { id: string; name: string; slug: string; is_active: boolean; account_count: number };

export type SectorTag = { slug: string; name: string; source: "ai" | "keyword" | "source" | "user" };

export function useSectors(activeOnly = false) {
  return useQuery({
    queryKey: ["sectors", activeOnly],
    queryFn: () => api<Sector[]>("/sectors", { query: { active_only: activeOnly || undefined } }),
    staleTime: 60_000,
  });
}

export function useAccountTypes(activeOnly = false) {
  return useQuery({
    queryKey: ["account-types", activeOnly],
    queryFn: () => api<AccountType[]>("/account-types", { query: { active_only: activeOnly || undefined } }),
    staleTime: 60_000,
  });
}

/** Display names for slugs; unknown slugs are shown as they are. */
export function sectorNames(slugs: string[] | null | undefined, sectors: { slug: string; name: string }[] = []): string {
  if (!slugs?.length) return "—";
  const names = new Map(sectors.map((s) => [s.slug, s.name]));
  return slugs.map((s) => names.get(s) ?? s).join(", ");
}

export const TAG_SOURCE_LABEL: Record<SectorTag["source"], string> = {
  ai: "AI",
  keyword: "keyword",
  source: "from source",
  user: "set by a person",
};

/** Comma or newline separated keywords, trimmed, without duplicates. */
export function parseKeywords(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[,\n]/)) {
    const k = part.trim();
    if (k && !out.some((o) => o.toLowerCase() === k.toLowerCase())) out.push(k);
  }
  return out;
}

export function toggle(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}
