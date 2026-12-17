"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";
import { SsoButtons } from "@/components/auth/sso-buttons";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { explainError } from "@/lib/explain";
import { useRegister } from "@/lib/queries";

export default function RegisterPage() {
  const register = useRegister();
  const router = useRouter();
  const [form, setForm] = React.useState({ email: "", password: "", display_name: "" });
  const tooShort = form.password.length > 0 && form.password.length < 12;
  const error = register.error ? explainError(register.error) : null;

  return (
    <Card>
      <CardHeader>
        <CardTitle as="h1" className="text-xl">Create your account</CardTitle>
        <CardDescription>Start with a 30-day Starter trial.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <SsoButtons />
        <form className="grid gap-4" noValidate onSubmit={(e) => {
          e.preventDefault();
          if (tooShort) return;
          register.mutate({ ...form, display_name: form.display_name || null }, {
            onSuccess: (me) => {
              toast.info("Check your email", { description: `We sent a verification link to ${me.email}. You need it to accept invites.` });
              router.replace("/onboarding");
            },
          });
        }}>
          <Field label="Name (optional)" htmlFor="name">
            <Input id="name" autoComplete="name" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
          </Field>
          <Field label="Work email" htmlFor="email">
            <Input id="email" type="email" autoComplete="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </Field>
          <Field label="Password" htmlFor="password" hint="At least 12 characters." error={tooShort ? "Use at least 12 characters." : null}>
            <Input id="password" type="password" autoComplete="new-password" required minLength={12} aria-invalid={tooShort}
              aria-describedby="password-hint" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </Field>
          {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
          <Button type="submit" disabled={register.isPending}>{register.isPending ? "Creating…" : "Create account"}</Button>
        </form>
        <p className="text-center text-sm text-muted-foreground">
          Have an account? <Link className="font-medium text-primary underline-offset-4 hover:underline" href="/login">Sign in</Link>
        </p>
      </CardContent>
    </Card>
  );
}
