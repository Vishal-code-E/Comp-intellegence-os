"use client";
import Link from "next/link";
import * as React from "react";
import { AddPagesForm } from "@/components/onboarding/add-pages-form";
import { CompetitorForm } from "@/components/onboarding/competitor-form";
import { CoverageNotice } from "@/components/onboarding/coverage-notice";
import { AppHeader } from "@/components/shell/header";
import { SignedIn } from "@/components/shell/signed-in";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import type { Schemas } from "@/lib/api/client";
import { explainError } from "@/lib/explain";
import { useCreateOrg, useSubscription } from "@/lib/queries";
import { cn } from "@/lib/utils";

const STEPS = ["Workspace", "Competitor", "Pages"] as const;

function Steps({ current }: { current: number }) {
  return (
    <ol className="mb-6 flex gap-2 text-sm" aria-label="Setup progress">
      {STEPS.map((s, i) => (
        <li key={s} aria-current={i === current ? "step" : undefined}
          className={cn("flex items-center gap-2 rounded-full border px-3 py-1",
            i === current ? "border-primary font-medium" : i < current ? "text-muted-foreground" : "text-muted-foreground opacity-80")}>
          <span aria-hidden>{i + 1}.</span> {s}{i < current && <span className="sr-only"> (done)</span>}
        </li>
      ))}
    </ol>
  );
}

function Wizard() {
  const createOrg = useCreateOrg();
  const [name, setName] = React.useState("");
  const [org, setOrg] = React.useState<Schemas["OrgOut"] | null>(null);
  const [competitor, setCompetitor] = React.useState<Schemas["CompetitorOut"] | null>(null);
  const [added, setAdded] = React.useState(false);
  const sub = useSubscription(org?.id ?? "");
  const step = !org ? 0 : !competitor ? 1 : 2;
  const error = createOrg.error ? explainError(createOrg.error) : null;

  return (
    <main id="main" className="mx-auto max-w-3xl px-4 py-8">
      <h1 className="mb-2 text-2xl font-semibold tracking-tight">Set up competitor monitoring</h1>
      <p className="mb-6 text-sm text-muted-foreground">Three steps: a workspace, a competitor, and the public pages to watch.</p>
      <Steps current={step} />
      {step === 0 && (
        <Card>
          <CardHeader><CardTitle>Create your workspace</CardTitle>
            <CardDescription>Your team, plan and usage live in a workspace. You&apos;ll be its Owner.</CardDescription></CardHeader>
          <CardContent>
            <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); createOrg.mutate(name.trim(), { onSuccess: setOrg }); }}>
              <Field label="Workspace name" htmlFor="org-name">
                <Input id="org-name" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Product Marketing" />
              </Field>
              {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
              <Button type="submit" className="justify-self-start" disabled={!name.trim() || createOrg.isPending}>
                {createOrg.isPending ? "Creating…" : "Create workspace"}
              </Button>
            </form>
          </CardContent>
        </Card>
      )}
      {step === 1 && org && (
        <Card>
          <CardHeader><CardTitle>Add a competitor</CardTitle>
            <CardDescription>Your {org.plan?.name ?? "plan"} allows {org.limits.competitors} competitors.</CardDescription></CardHeader>
          <CardContent><CompetitorForm orgId={org.id} onCreated={setCompetitor} /></CardContent>
        </Card>
      )}
      {step === 2 && org && competitor && (
        <div className="grid gap-4">
          <Card>
            <CardHeader><CardTitle>Pick pages to watch for {competitor.name}</CardTitle>
              <CardDescription>Use approved public pages: the pricing page works best.</CardDescription></CardHeader>
            <CardContent className="grid gap-4">
              <CoverageNotice />
              <AddPagesForm orgId={org.id} competitorId={competitor.id}
                minInterval={sub.data?.effective_limits.min_interval_seconds ?? org.limits.min_interval_seconds}
                onAdded={() => setAdded(true)} />
            </CardContent>
          </Card>
          <div className="flex gap-2">
            <Button asChild variant={added ? "default" : "outline"}>
              <Link href={`/orgs/${org.id}/watchlist`}>{added ? "Go to watchlist" : "Skip for now"}</Link>
            </Button>
          </div>
        </div>
      )}
    </main>
  );
}

export default function OnboardingPage() {
  return <SignedIn>{(me) => (<><AppHeader me={me} /><Wizard /></>)}</SignedIn>;
}
