"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { AuthHeading } from "@/components/auth/auth-heading";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { explainError } from "@/lib/explain";
import { useResetPassword } from "@/lib/queries";

function ResetForm() {
  const token = useSearchParams().get("token");
  const router = useRouter();
  const reset = useResetPassword();
  const [password, setPassword] = React.useState("");
  const [confirm, setConfirm] = React.useState("");
  const tooShort = password.length > 0 && password.length < 12;
  const mismatch = confirm.length > 0 && confirm !== password;
  const error = reset.error ? explainError(reset.error) : null;
  if (!token) {
    return (
      <Alert tone="danger" title="This link is incomplete">
        Open the full link from the email, or <Link className="font-bold underline" href="/forgot-password">ask for a new one</Link>.
      </Alert>
    );
  }
  return (
    <form className="grid gap-4" noValidate onSubmit={(e) => {
      e.preventDefault();
      if (tooShort || mismatch || !password) return;
      reset.mutate({ token, password }, { onSuccess: () => router.replace("/login?reset=1") });
    }}>
      <Field label="New password" htmlFor="password" hint="At least 12 characters." error={tooShort ? "Use at least 12 characters." : null}>
        <Input id="password" type="password" autoComplete="new-password" required minLength={12} aria-invalid={tooShort}
          value={password} onChange={(e) => setPassword(e.target.value)} />
      </Field>
      <Field label="Repeat new password" htmlFor="confirm" error={mismatch ? "The passwords don't match." : null}>
        <Input id="confirm" type="password" autoComplete="new-password" required aria-invalid={mismatch}
          value={confirm} onChange={(e) => setConfirm(e.target.value)} />
      </Field>
      {error && (
        <Alert tone="danger" title={error.title}>
          {error.detail} <Link className="font-bold underline" href="/forgot-password">Get a new link</Link>
        </Alert>
      )}
      <Button type="submit" size="hero" disabled={reset.isPending}>{reset.isPending ? "Saving…" : "Set new password"}</Button>
    </form>
  );
}

export default function ResetPasswordPage() {
  return (
    <>
      <AuthHeading title="Choose a new password">You&apos;ll be signed out everywhere and can sign in with it right away.</AuthHeading>
      <div className="grid gap-5"><React.Suspense><ResetForm /></React.Suspense></div>
    </>
  );
}
