"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";
import { SsoButtons } from "@/components/auth/sso-buttons";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { AuthHeading } from "@/components/auth/auth-heading";
import { Field, Input } from "@/components/ui/input";
import { explainError } from "@/lib/explain";
import { LEGAL_READY } from "@/lib/legal";
import { isPlanCode, planByCode } from "@/lib/plans";
import { useRegister } from "@/lib/queries";

function planNote(code: string | null): string {
  const trial = "You start on a 30-day Starter trial.";
  if (!isPlanCode(code) || code === "starter") return trial;
  return `${trial} Switch to ${planByCode(code).name} under Billing whenever you're ready.`;
}

function RegisterForm() {
  const params = useSearchParams();
  const plan = params.get("plan");
  const register = useRegister();
  const router = useRouter();
  const [form, setForm] = React.useState({ email: "", password: "", display_name: "" });
  const tooShort = form.password.length > 0 && form.password.length < 12;
  const error = register.error ? explainError(register.error) : null;

  return (
    <>
      <AuthHeading title="Create your account">{planNote(plan)} No card needed.</AuthHeading>
      <div className="grid gap-5">
        <SsoButtons />
        <form className="grid gap-4" noValidate onSubmit={(e) => {
          e.preventDefault();
          if (tooShort) return;
          register.mutate({ ...form, display_name: form.display_name || null }, {
            onSuccess: (me) => {
              toast.info("Verify your email", { description: `A verification link to ${me.email} is queued for delivery. You need it to accept invites.` });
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
          <Button type="submit" size="hero" disabled={register.isPending}>{register.isPending ? "Creating…" : "Create account"}</Button>
        </form>
        {LEGAL_READY && (
          <p className="text-center text-[0.86rem] text-steel">
            By creating an account you accept the <Link className="font-bold text-cobalt underline" href="/terms">Terms</Link>.
            The <Link className="font-bold text-cobalt underline" href="/privacy">Privacy Policy</Link> says how we use your data.
          </p>
        )}
        <p className="text-center text-steel">
          Already have an account? <Link className="font-bold text-cobalt hover:underline" href="/login">Sign in</Link>
        </p>
      </div>
    </>
  );
}

export default function RegisterPage() {
  return <React.Suspense><RegisterForm /></React.Suspense>;
}
