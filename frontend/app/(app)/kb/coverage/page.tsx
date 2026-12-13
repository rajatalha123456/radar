"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { api } from "@/lib/api";
import type { CoverageReport } from "@/lib/signals";

// Knowledge-base coverage by sector (SEC-05): where the AI has nothing to work with.
export default function CoveragePage() {
  const report = useQuery({ queryKey: ["reports", "kb-coverage"], queryFn: () => api<CoverageReport>("/reports/kb-coverage") });
  return (
    <>
      <PageHeader
        title="Knowledge base coverage"
        description="Capabilities, case studies and products per sector. Gaps mean weaker scores and drafts."
        actions={
          <Button variant="outline" asChild>
            <Link href="/kb">Back to the knowledge base</Link>
          </Button>
        }
      />
      <ErrorText error={report.error} />
      {report.isLoading ? <Loading /> : null}
      {report.data ? (
        <Card>
          <CardContent className="overflow-x-auto pt-5">
            <p className="mb-3 text-sm">
              {report.data.with_warnings} of {report.data.sectors.length} sectors have gaps.
            </p>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-muted-foreground">
                  <th className="py-2 pr-3 font-medium">Sector</th>
                  <th className="py-2 pr-3 font-medium">Capabilities</th>
                  <th className="py-2 pr-3 font-medium">Case studies</th>
                  <th className="py-2 pr-3 font-medium">Products</th>
                  <th className="py-2 font-medium">Gaps</th>
                </tr>
              </thead>
              <tbody>
                {report.data.sectors.map((s) => (
                  <tr key={s.slug} data-testid="coverage-row" className="border-b border-border last:border-0">
                    <td className="py-2 pr-3">{s.name}</td>
                    <td className="py-2 pr-3">{s.capabilities}</td>
                    <td className="py-2 pr-3">{s.case_studies}</td>
                    <td className="py-2 pr-3">{s.products}</td>
                    <td className="py-2">
                      {s.warnings.length ? (
                        s.warnings.map((w) => (
                          <Badge key={w} variant="warning">
                            {w}
                          </Badge>
                        ))
                      ) : (
                        <Badge variant="success">Covered</Badge>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      ) : null}
    </>
  );
}
