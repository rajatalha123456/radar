"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { ErrorText } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/input";
import type { ImportReport } from "@/lib/accounts";
import { api } from "@/lib/api";

/** CSV upload with the import report (AM-02, AM-10): created, filled, skipped, duplicates. */
export function ImportForm({
  path,
  columns,
  onDone,
}: {
  path: string;
  columns: string;
  onDone: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append("file", file as File);
      return api<ImportReport>(path, { method: "POST", form });
    },
    onSuccess: onDone,
  });
  const r = upload.data;
  return (
    <div className="grid gap-4">
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (file) upload.mutate();
        }}
      >
        <Field label="CSV file" hint={`Columns (header row): ${columns}. UTF-8, up to 5 MB.`}>
          <Input type="file" accept=".csv,text/csv" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </Field>
        <ErrorText error={upload.error} />
        <div className="flex justify-end">
          <Button type="submit" disabled={!file || upload.isPending}>
            {upload.isPending ? "Importing…" : "Import"}
          </Button>
        </div>
      </form>
      {r ? (
        <div className="grid gap-2 rounded-md border border-border p-3 text-sm" role="status">
          <p>
            <strong>{r.created}</strong> created, <strong>{r.updated}</strong> filled in, <strong>{r.skipped}</strong> skipped.
          </p>
          {r.possible_duplicates.length ? (
            <div>
              <p className="font-medium">Possible duplicates ({r.possible_duplicates.length})</p>
              <ul className="list-disc pl-5 text-xs">
                {r.possible_duplicates.slice(0, 20).map((d) => (
                  <li key={`${d.line}-${d.id}`}>
                    Line {d.line}: {d.name} looks like {d.similar_to}
                  </li>
                ))}
              </ul>
              <p className="text-xs text-muted-foreground">Review and merge them on the Duplicates page.</p>
            </div>
          ) : null}
          {r.errors.length ? (
            <div>
              <p className="font-medium text-destructive">Problems ({r.errors.length})</p>
              <ul className="list-disc pl-5 text-xs">
                {r.errors.slice(0, 20).map((e, i) => (
                  <li key={i}>
                    Line {e.line}: {e.error}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
