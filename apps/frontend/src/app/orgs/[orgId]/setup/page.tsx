"use client";
import * as React from "react";
import { CoverageNotice } from "@/components/onboarding/coverage-notice";
import { FindPages } from "@/components/setup/find-pages";
import { Steps } from "@/components/setup/steps";
import { useOrgCtx } from "@/components/shell/org-context";

export default function SetupPage() {
  const { orgId, role, readOnly } = useOrgCtx();
  const [at, setAt] = React.useState(1);
  return (
    <div className="mx-auto grid w-full max-w-[760px] gap-4">
      <h1 className="sr-only">Find pages</h1>
      <Steps at={at} />
      <FindPages orgId={orgId} role={role} readOnly={readOnly} onStepChange={setAt} doneHref={`/orgs/${orgId}/watchlist`} />
      <CoverageNotice />
    </div>
  );
}
