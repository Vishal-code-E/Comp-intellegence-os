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
import { keys, useBillingPortal, useCancelPlanChange, useCheckout, useSubscription, useUsage } from "@/lib/queries";
import { toastError } from "@/lib/toast";
import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";

const RETURN_NOTES: Record<string, { tone: "info" | "neutral"; title: string; body: string }> = {
  success: { tone: "info", title: "Payment received by Stripe",
    body: "Your plan and add-ons update here as soon as Stripe confirms the payment, usually within a few seconds." },
  canceled: { tone: "neutral", title: "Checkout canceled", body: "Nothing was charged and nothing changed." },
  portal: { tone: "neutral", title: "Back from the billing portal", body: "Changes made there show here once Stripe confirms them." },
};

/** ?billing=success|canceled|portal when Stripe sends the browser back.
 * Read once on mount (no Suspense boundary needed). After a successful
 * checkout, refresh for half a minute while the webhook arrives. */
function useBillingReturn(orgId: string) {
  const qc = useQueryClient();
  const [ret, setRet] = React.useState<string | null>(null);
  React.useEffect(() => {
    setRet(new URLSearchParams(window.location.search).get("billing"));
  }, []);
  React.useEffect(() => {
    if (ret !== "success" && ret !== "portal") return;
    let n = 0;
    const t = window.setInterval(() => {
      qc.invalidateQueries({ queryKey: keys.subscription(orgId) });
      qc.invalidateQueries({ queryKey: keys.usage(orgId) });
      if (++n >= 10) window.clearInterval(t);
    }, 3000);
    return () => window.clearInterval(t);
  }, [ret, orgId, qc]);
  return ret && RETURN_NOTES[ret] ? RETURN_NOTES[ret] : null;
}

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
  const checkout = useCheckout(orgId);
  const portal = useBillingPortal(orgId);
  const returned = useBillingReturn(orgId);

  return (
    <>
      <PageHeader title="Usage & billing" description="Logical checks, seats and pages for this cycle, and what a change would cost." />
      <QueryState query={usage} loadingLabel="Loading usage">
        {(u) => (
          <div className="grid gap-6">
            {returned && <Alert tone={returned.tone} title={returned.title}>{returned.body}</Alert>}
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
                <MeterCard title="Browser seconds" meter={u.browser_seconds} note="Used only for pages that need a browser to show prices." />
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
                    <div className="flex flex-wrap items-center gap-2" aria-label="Billing account">
                      {!s.billing.has_provider_subscription && (
                        <GatedButton role={role} action="manageBilling" readOnly={readOnly} size="sm"
                          disabled={!s.billing.checkout_available || checkout.isPending}
                          disabledReason={s.billing.checkout_available ? null : "Billing isn't set up on this server yet."}
                          onClick={() => checkout.mutate({}, { onError: (e) => toastError(e) })}>
                          {s.status === "canceled" ? "Subscribe again" : `Subscribe to ${s.plan.name}`}
                        </GatedButton>
                      )}
                      {s.billing.portal_available && (
                        <GatedButton role={role} action="manageBilling" readOnly={readOnly} size="sm" variant="outline"
                          disabled={portal.isPending} onClick={() => portal.mutate(undefined, { onError: (e) => toastError(e) })}>
                          Manage billing
                        </GatedButton>
                      )}
                      <span className="text-xs text-muted-foreground">
                        {s.billing.checkout_available ? "Payments run on Stripe in test mode. Invoices, payment method and cancellation are in the billing portal." : "Billing isn't set up on this server yet."}
                      </span>
                    </div>
                    <PlanOptions orgId={orgId} current={s.plan} role={role} readOnly={readOnly} billing={s.billing} />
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
