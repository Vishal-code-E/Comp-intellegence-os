"use client";
import { GatedButton } from "@/components/role-gate";
import { QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { PlanOptions } from "@/components/usage/plan-options";
import { QuotaBanner } from "@/components/usage/quota-banner";
import { UsagePreview } from "@/components/usage/usage-preview";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Meter } from "@/components/ui/meter";
import type { Schemas } from "@/lib/api/client";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { useCancelPlanChange, useSubscription, useUsage } from "@/lib/queries";

function MeterCard({ title, meter, note }: { title: string; meter: Schemas["Meter"]; note?: string }) {
  return (
    <Card className="grid gap-2 p-4">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium">{title}</h3>
        <span className="text-sm tabular-nums">{meter.used.toLocaleString()} / {(meter.limit ?? 0).toLocaleString()}</span>
      </div>
      <Meter label={title} used={meter.used} limit={meter.limit} />
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </Card>
  );
}

export default function UsagePage() {
  const { orgId, role, readOnly } = useOrgCtx();
  const usage = useUsage(orgId);
  const sub = useSubscription(orgId);
  const cancel = useCancelPlanChange(orgId);

  return (
    <>
      <PageHeader title="Usage & billing" description="Logical checks, seats and pages for this cycle, and what a change would cost." />
      <QueryState query={usage} loadingLabel="Loading usage">
        {(u) => (
          <div className="grid gap-6">
            <QuotaBanner usage={u} />
            <section aria-labelledby="checks-title" className="grid gap-3">
              <Card>
                <CardHeader>
                  <CardTitle id="checks-title">Logical checks this cycle</CardTitle>
                  <CardDescription>{fmtDate(u.cycle.start)} – {fmtDate(u.cycle.end)} ({Math.round(u.cycle.days)} days) · resets {fmtDateTime(u.next_reset)}</CardDescription>
                </CardHeader>
                <CardContent className="grid gap-4">
                  <Meter label="Logical checks used" used={u.checks.used} limit={u.checks.limit} className="h-3" />
                  <dl className="grid grid-cols-2 gap-4 text-sm md:grid-cols-4">
                    <div><dt className="text-muted-foreground">Used</dt><dd className="text-xl font-semibold tabular-nums">{u.checks.committed.toLocaleString()}</dd></div>
                    <div><dt className="text-muted-foreground">Reserved (in progress)</dt><dd className="text-xl font-semibold tabular-nums">{u.checks.reserved.toLocaleString()}</dd></div>
                    <div><dt className="text-muted-foreground">Remaining</dt><dd className="text-xl font-semibold tabular-nums" data-testid="checks-remaining">{(u.checks.remaining ?? 0).toLocaleString()}</dd></div>
                    <div><dt className="text-muted-foreground">Allowance</dt><dd className="text-xl font-semibold tabular-nums">{(u.checks.limit ?? 0).toLocaleString()}</dd></div>
                  </dl>
                  <p className="text-sm">
                    Current schedules use about <strong>{u.checks.projected_cycle_checks.toLocaleString()}</strong> checks per cycle.{" "}
                    {u.checks.projected_exhaustion_at
                      ? <>At this rate checks run out on <strong>{fmtDateTime(u.checks.projected_exhaustion_at)}</strong>, before the reset.</>
                      : "At this rate they last until the reset."}
                  </p>
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="text-muted-foreground">Alerts sent this cycle:</span>
                    {[70, 90, 100].map((t) => (
                      <Badge key={t} tone={u.checks.alerts_sent.includes(t) ? (t === 100 ? "danger" : "warning") : "muted"}>
                        {t}%{u.checks.alerts_sent.includes(t) ? " sent" : ""}
                      </Badge>
                    ))}
                  </div>
                </CardContent>
              </Card>
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                <MeterCard title="Seats" meter={u.seats} note={`${u.seats.members} members + ${u.seats.pending_invites} pending invites`} />
                <MeterCard title="Active pages" meter={u.active_pages} />
                <MeterCard title="Competitors" meter={u.competitors} />
                <MeterCard title="Browser seconds" meter={u.browser_seconds} note="Rendering isn't used yet." />
              </div>
            </section>

            <section aria-labelledby="preview-title">
              <Card>
                <CardHeader>
                  <CardTitle id="preview-title">What if you add pages?</CardTitle>
                  <CardDescription>Projected from the real cycle lengths. Nothing is created.</CardDescription>
                </CardHeader>
                <CardContent><UsagePreview orgId={orgId} minInterval={sub.data?.effective_limits.min_interval_seconds} /></CardContent>
              </Card>
            </section>

            <section aria-labelledby="plan-title" className="grid gap-3">
              <h2 id="plan-title" className="text-lg font-semibold">Plan</h2>
              <QueryState query={sub} loadingLabel="Loading subscription">
                {(s) => (
                  <div className="grid gap-4">
                    <p className="text-sm">
                      <strong>{s.plan.name}</strong> · {s.status === "trialing" ? "trial" : s.status} · next reset {fmtDate(s.next_reset)}
                      {s.grace_until && <> · grace period until {fmtDate(s.grace_until)}</>}
                    </p>
                    {s.pending_change && (
                      <Alert tone="info" title={`Change to ${s.pending_change.to_plan.name} scheduled for ${fmtDate(s.pending_change.effective_at)}`}>
                        <GatedButton role={role} action="changePlan" readOnly={readOnly} size="sm" variant="outline" className="mt-2"
                          disabled={cancel.isPending} onClick={() => cancel.mutate()}>Cancel scheduled change</GatedButton>
                      </Alert>
                    )}
                    <PlanOptions orgId={orgId} current={s.plan} role={role} readOnly={readOnly} />
                  </div>
                )}
              </QueryState>
            </section>
          </div>
        )}
      </QueryState>
    </>
  );
}
