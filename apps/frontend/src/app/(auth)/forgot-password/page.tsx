"use client";
import Link from "next/link";
import * as React from "react";
import { AuthHeading } from "@/components/auth/auth-heading";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { explainError } from "@/lib/explain";
import { useForgotPassword } from "@/lib/queries";

export default function ForgotPasswordPage() {
  const forgot = useForgotPassword();
  const [email, setEmail] = React.useState("");
  const error = forgot.error ? explainError(forgot.error) : null;
  return (
    <>
      <AuthHeading title="Reset your password">We&apos;ll email you a link to choose a new one.</AuthHeading>
      <div className="grid gap-5">
        {forgot.isSuccess ? (
          <Alert tone="info" title="Check your email">
            If an account uses {email}, a reset link is on its way. It works once, for one hour.
          </Alert>
        ) : (
          <form className="grid gap-4" noValidate onSubmit={(e) => { e.preventDefault(); if (email) forgot.mutate(email); }}>
            <Field label="Email address" htmlFor="email">
              <Input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
            <Button type="submit" size="hero" disabled={forgot.isPending || !email}>{forgot.isPending ? "Sending…" : "Send reset link"}</Button>
          </form>
        )}
        <p className="text-center text-steel">
          Remembered it? <Link className="font-bold text-cobalt hover:underline" href="/login">Sign in</Link>
        </p>
      </div>
    </>
  );
}
