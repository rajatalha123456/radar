"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { AIStatusBadge, DaysLeftBadge, ScoreBadge, StageBadge } from "@/components/tender-badges";
import { Badge } from "@/components/ui/badge";
import { Empty } from "@/components/ui/feedback";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { humanize, type TenderListItem } from "@/lib/tenders";
import { sectorNames, useSectors } from "@/lib/sectors";
import { formatDateTime } from "@/lib/utils";

export function TenderTable({ items }: { items: TenderListItem[] }) {
  const router = useRouter();
  const sectors = useSectors();
  if (items.length === 0) return <Empty>No tenders match these filters.</Empty>;
  return (
    <Table>
      <THead>
        <TR className="hover:bg-transparent">
          <TH>Score</TH>
          <TH>Tender</TH>
          <TH>Sector</TH>
          <TH>Closing</TH>
          <TH>Stage</TH>
        </TR>
      </THead>
      <TBody>
        {items.map((t) => (
          <TR key={t.id} className="cursor-pointer" onClick={() => router.push(`/tenders/${t.id}`)}>
            <TD>
              <ScoreBadge score={t.score} />
            </TD>
            <TD className="max-w-xl">
              <Link href={`/tenders/${t.id}`} className="font-medium hover:underline" dir="auto" onClick={(e) => e.stopPropagation()}>
                {t.title}
              </Link>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <span dir="auto">{t.agency_name ?? "Unknown agency"}</span>
                {t.external_ref ? <span>· {t.external_ref}</span> : null}
                {t.origin !== "crawler" ? <Badge variant="outline">{humanize(t.origin)}</Badge> : null}
                <AIStatusBadge status={t.ai_status} />
              </div>
            </TD>
            <TD className="text-xs">{sectorNames(t.sectors, sectors.data)}</TD>
            <TD className="whitespace-nowrap text-xs">
              <div>{formatDateTime(t.closing_at)}</div>
              <div className="mt-1">
                <DaysLeftBadge days={t.days_left} />
              </div>
            </TD>
            <TD>
              <StageBadge stage={t.stage} />
            </TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}
