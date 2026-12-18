"use client";
import Link from "next/link";
import * as React from "react";
import { Brand } from "@/components/brand/icon";
import { CoverageNotice } from "@/components/onboarding/coverage-notice";
import { FindPages, Panel, PanelIntro } from "@/components/setup/find-pages";
import { Steps } from "@/components/setup/steps";
import { AccountMenu } from "@/components/shell/app-shell";
import { SignedIn } from "@/components/shell/signed-in";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import type { Schemas } from "@/lib/api/client";
import { explainError } from "@/lib/explain";
import { useCreateOrg } from "@/lib/queries";

function Wizard({ me }: { me: Schemas["MeOut"] }) {
  const createOrg = useCreateOrg();
  const [name, setName] = React.useState("");
  const [org, setOrg] = React.useState<Schemas["OrgOut"] | null>(null);
  const [at, setAt] = React.useState(0);
  const [added, setAdded] = React.useState(false);
  const error = createOrg.error ? explainError(createOrg.error) : null;
  const onStep = React.useCallback((i: number) => setAt(i), []);

  return (
    <div className="sm-setup-bg min-h-dvh bg-mist">
      <header className="mx-auto flex w-[min(1100px,92%)] items-center justify-between py-6">
        <Link href="/" aria-label="Signalmark home"><Brand className="gap-[7px] text-[1.2rem]" markClassName="size-[27px] text-cobalt" /></Link>
        <AccountMenu me={me} />
      </header>
      <main id="main" className="mx-auto grid w-[min(760px,92%)] gap-4 pb-16 pt-4">
        <div className="text-center">
          <h1 className="text-[clamp(2rem,3.2vw,2.7rem)] font-bold leading-[1.1] tracking-[-0.055em]">Set up competitor monitoring</h1>
          <p className="mt-2 text-steel">A workspace, a competitor, and the public pages to watch.</p>
        </div>
        <Steps at={org ? at : 0} />
        {!org ? (
          <Panel>
            <PanelIntro title="Create your workspace" icon={false}>
              Your team, plan and usage live in a workspace. You&apos;ll be its Owner, on a 30-day Starter trial.
            </PanelIntro>
            <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); createOrg.mutate(name.trim(), { onSuccess: (o) => { setOrg(o); setAt(1); } }); }}>
              <Field label="Workspace name" htmlFor="org-name">
                <Input id="org-name" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Product Marketing" />
              </Field>
              {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
              <Button type="submit" size="lg" className="justify-self-start" disabled={!name.trim() || createOrg.isPending}>
                {createOrg.isPending ? "Creating…" : "Create workspace"}
              </Button>
            </form>
          </Panel>
        ) : (
          <>
            <FindPages orgId={org.id} role="owner" readOnly={false} onStepChange={onStep}
              onAdded={() => setAdded(true)} />
            <CoverageNotice />
            {at < 3 && (
              <Button asChild variant={added ? "default" : "outline"} className="justify-self-start">
                <Link href={`/orgs/${org.id}/watchlist`}>{added ? "Go to watchlist" : "Skip for now"}</Link>
              </Button>
            )}
          </>
        )}
      </main>
    </div>
  );
}

export default function OnboardingPage() {
  return <SignedIn>{(me) => <Wizard me={me} />}</SignedIn>;
}
