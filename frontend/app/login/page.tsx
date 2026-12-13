"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorText } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/input";
import { api, ApiError, type Me } from "@/lib/api";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const [needTotp, setNeedTotp] = useState(false);

  // The values are read from the form when it is sent, not kept in React state: a password
  // manager (or a fast typist) can fill the fields before the page has hydrated, and state
  // would then still be empty.
  const login = useMutation({
    mutationFn: (form: FormData) =>
      api<Me>("/auth/login", {
        method: "POST",
        body: {
          email: String(form.get("email") ?? ""),
          password: String(form.get("password") ?? ""),
          totp_code: needTotp ? String(form.get("totp") ?? "") : undefined,
        },
      }),
    onSuccess: (me) => {
      qc.setQueryData(["me"], me);
      const raw = params.get("next");
      const next = raw && raw.startsWith("/") && !raw.startsWith("//") ? raw : "/";
      router.replace(me.must_change_password ? `/change-password?next=${encodeURIComponent(next)}` : next);
    },
    onError: (err) => {
      if (err instanceof ApiError && err.code === "totp_required") setNeedTotp(true);
    },
  });

  const error =
    login.error instanceof ApiError && login.error.code === "totp_required" ? null : login.error;

  return (
    <Card className="w-full max-w-sm">
      <CardHeader>
        <CardTitle className="text-xl">Novu Deal Radar</CardTitle>
        <CardDescription>Sign in with your NovuLabs account.</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-4"
          method="post"
          onSubmit={(e) => {
            e.preventDefault();
            login.mutate(new FormData(e.currentTarget));
          }}
        >
          <Field label="Email">
            <Input type="email" name="email" autoComplete="username" required />
          </Field>
          <Field label="Password">
            <Input type="password" name="password" autoComplete="current-password" required />
          </Field>
          {needTotp ? (
            <Field label="Two-factor code" hint="Enter the 6-digit code from your authenticator app.">
              <Input name="totp" inputMode="numeric" autoComplete="one-time-code" autoFocus />
            </Field>
          ) : null}
          <ErrorText error={error} />
          <Button type="submit" disabled={login.isPending}>
            {login.isPending ? "Signing in…" : "Sign in"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export default function LoginPage() {
  return (
    <main className="grid min-h-screen place-items-center p-4">
      <Suspense>
        <LoginForm />
      </Suspense>
    </main>
  );
}
