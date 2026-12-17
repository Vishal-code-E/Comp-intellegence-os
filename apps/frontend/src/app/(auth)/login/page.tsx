"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { SsoButtons } from "@/components/auth/sso-buttons";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { explainError } from "@/lib/explain";
import { safeNext } from "@/lib/nav";
import { useLogin } from "@/lib/queries";

function LoginForm() {
  const params = useSearchParams();
  const router = useRouter();
  const login = useLogin();
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const error = login.error ? explainError(login.error) : null;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    login.mutate({ email, password }, {
      onSuccess: () => router.replace(safeNext(params.get("next"))),
    });
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle as="h1" className="text-xl">Sign in</CardTitle>
        <CardDescription>Competitor pricing intelligence for your team.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {params.get("expired") && <Alert tone="warning" title="Your session ended">Sign in again to continue.</Alert>}
        {params.get("verified") && <Alert tone="info" title="Email verified">You can sign in now.</Alert>}
        <SsoButtons />
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field label="Email" htmlFor="email">
            <Input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field label="Password" htmlFor="password">
            <Input id="password" type="password" autoComplete="current-password" required value={password}
              onChange={(e) => setPassword(e.target.value)} />
          </Field>
          {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
          <Button type="submit" disabled={login.isPending}>{login.isPending ? "Signing in…" : "Sign in"}</Button>
        </form>
        <p className="text-center text-sm text-muted-foreground">
          New here? <Link className="font-medium text-primary underline-offset-4 hover:underline" href="/register">Create an account</Link>
        </p>
      </CardContent>
    </Card>
  );
}

export default function LoginPage() {
  return <React.Suspense><LoginForm /></React.Suspense>;
}
