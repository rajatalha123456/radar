"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorText, Loading } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { useMe } from "@/lib/auth";

// First login after an Admin set the password (or the first admin's setup password): the API
// refuses everything else until the user has chosen their own.
function ChangePasswordForm() {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const { data: me, error: meError } = useMe();
  const [mismatch, setMismatch] = useState(false);
  const raw = params.get("next");
  const next = raw && raw.startsWith("/") && !raw.startsWith("//") && raw !== "/change-password" ? raw : "/";

  useEffect(() => {
    if (meError instanceof ApiError && meError.status === 401) router.replace("/login");
  }, [meError, router]);

  const change = useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) => api("/auth/password", { method: "POST", body }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["me"] });
      router.replace(next);
    },
  });

  if (!me) return <Loading label="Checking your session…" />;

  return (
    <Card className="w-full max-w-sm">
      <CardHeader>
        <CardTitle className="text-xl">Choose your password</CardTitle>
        <CardDescription>
          {me.must_change_password
            ? "Your password was set by an administrator. Choose your own before you continue."
            : "Change your password."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          method="post"
          onSubmit={(e) => {
            e.preventDefault();
            const form = new FormData(e.currentTarget);
            const fresh = String(form.get("new_password") ?? "");
            const repeat = String(form.get("repeat_password") ?? "");
            setMismatch(fresh !== repeat);
            if (fresh !== repeat) return;
            change.mutate({ current_password: String(form.get("current_password") ?? ""), new_password: fresh });
          }}
        >
          <Field label="Current password">
            <Input type="password" name="current_password" autoComplete="current-password" required />
          </Field>
          <Field label="New password" hint="At least 12 characters, different from the current one.">
            <Input type="password" name="new_password" autoComplete="new-password" minLength={12} required />
          </Field>
          <Field label="Repeat the new password">
            <Input type="password" name="repeat_password" autoComplete="new-password" minLength={12} required />
          </Field>
          {mismatch ? (
            <p role="alert" className="text-sm text-destructive">
              The two new passwords are not the same.
            </p>
          ) : null}
          <ErrorText error={change.error} />
          <Button type="submit" disabled={change.isPending}>
            {change.isPending ? "Saving…" : "Save and continue"}
          </Button>
          <Button
            type="button"
            variant="ghost"
            onClick={async () => {
              await api("/auth/logout", { method: "POST" }).catch(() => undefined);
              qc.clear();
              router.replace("/login");
            }}
          >
            Log out
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export default function ChangePasswordPage() {
  return (
    <main className="grid min-h-screen place-items-center p-4">
      <Suspense>
        <ChangePasswordForm />
      </Suspense>
    </main>
  );
}
