import { Download } from "lucide-react";

import { csvUrl } from "@/lib/analytics";
import type { Query } from "@/lib/api";

// AN-03: download one list or chart as CSV. A plain link: the browser sends the session
// cookie, the server checks the list's own permission and logs the export.
export function ExportButton({
  entity,
  query,
  label = "Export CSV",
}: {
  entity: string;
  query?: Query;
  label?: string;
}) {
  return (
    <a
      href={csvUrl(entity, query)}
      download
      data-testid={`export-${entity}`}
      className="inline-flex h-9 items-center gap-2 rounded-md border border-border bg-card px-3 text-sm font-medium hover:bg-muted"
    >
      <Download className="size-4" aria-hidden /> {label}
    </a>
  );
}
