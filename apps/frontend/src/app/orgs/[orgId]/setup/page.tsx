"use client";
import * as React from "react";
import { AddPagesForm } from "@/components/onboarding/add-pages-form";
import { CompetitorForm } from "@/components/onboarding/competitor-form";
import { CoverageNotice } from "@/components/onboarding/coverage-notice";
import { QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Alert } from "@/components/ui/alert";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Select } from "@/components/ui/input";
import { useCompetitors, useSubscription } from "@/lib/queries";
import { can, requiredRoles } from "@/lib/roles";

export default function SetupPage() {
  const { orgId, role, readOnly } = useOrgCtx();
  const competitors = useCompetitors(orgId);
  const sub = useSubscription(orgId);
  const [selected, setSelected] = React.useState("");
  const canAddCompetitor = can(role, "manageCompetitors", readOnly);
  const canAddPages = can(role, "manageWatches", readOnly);

  return (
    <>
      <PageHeader title="Add competitor or pages" description="Choose approved public pages to monitor." />
      {!canAddPages ? (
        <Alert tone="neutral" title="View only">Adding pages requires the {requiredRoles("manageWatches")} role.</Alert>
      ) : (
        <div className="grid gap-6">
          <Card>
            <CardHeader><CardTitle>New competitor</CardTitle>
              <CardDescription>{canAddCompetitor ? "Add a company to track." : `Requires the ${requiredRoles("manageCompetitors")} role.`}</CardDescription></CardHeader>
            {canAddCompetitor && <CardContent><CompetitorForm orgId={orgId} onCreated={(c) => setSelected(c.id)} /></CardContent>}
          </Card>
          <Card>
            <CardHeader><CardTitle>Pages to watch</CardTitle></CardHeader>
            <CardContent className="grid gap-4">
              <QueryState query={competitors} isEmpty={(d) => d.length === 0}
                empty={<p className="text-sm text-muted-foreground">Add a competitor first.</p>}>
                {(list) => (
                  <>
                    <Field label="Competitor" htmlFor="setup-competitor">
                      <Select id="setup-competitor" value={selected} onChange={(e) => setSelected(e.target.value)}>
                        <option value="">Choose a competitor</option>
                        {list.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                      </Select>
                    </Field>
                    <CoverageNotice />
                    {selected && (
                      <AddPagesForm key={selected} orgId={orgId} competitorId={selected}
                        minInterval={sub.data?.effective_limits.min_interval_seconds} />
                    )}
                  </>
                )}
              </QueryState>
            </CardContent>
          </Card>
        </div>
      )}
    </>
  );
}
