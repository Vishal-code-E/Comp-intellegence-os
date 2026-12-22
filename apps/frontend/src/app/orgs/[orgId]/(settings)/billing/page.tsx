"use client";
import { useQueryClient } from "@tanstack/react-query";
import { CreditCard } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { CheckoutResult } from "@/components/billing/checkout-result";
import { GatedButton } from "@/components/role-gate";
import { QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { PlanOptions } from "@/components/usage/plan-options";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { checkoutHref } from "@/lib/checkout";
import { fmtDate, fmtMoneyMinor } from "@/lib/format";
import { keys, useBillingPortal, useCancelPlanChange, useSubscription } from "@/lib/queries";
import { can } from "@/lib/roles";
import { toastError } from "@/lib/toast";

const RETURN_NOTES: Record<string, { tone: "info" | "neutral"; title: string; body: string }> = {
  canceled: { tone: "neutral", title: "Checkout canceled", body: "Nothing was charged and nothing changed." },
  portal: { tone: "neutral", title: "Back from the billing portal", body: "Changes made there show here once Stripe confirms them." },
};

const STATUS_TONE = { active: "success", trialing: "info", past_due: "warning", canceled: "danger" } as const;

/** ?billing=success|canceled|portal when Stripe sends the browser back. After
 * the portal, refresh for half a minute while the webhook arrives; success is
 * checked with the server by CheckoutResult. */
function useBillingReturn(orgId: string) {
  const qc = useQueryClient();
  const [ret, setRet] = React.useState<string | null>(null);
  React.useEffect(() => { setRet(new URLSearchParams(window.location.search).get("billing")); }, []);
  React.useEffect(() => {
    if (ret !== "portal") return;
    let n = 0;
    const t = window.setInterval(() => {
      qc.invalidateQueries({ queryKey: keys.subscription(orgId) });
      qc.invalidateQueries({ queryKey: keys.usage(orgId) });
      if (++n >= 10) window.clearInterval(t);
    }, 3000);
    return () => window.clearInterval(t);
  }, [ret, orgId, qc]);
  return ret;
}

export default function BillingPage() {
  const { orgId, role, readOnly } = useOrgCtx();
  const sub = useSubscription(orgId);
  const cancel = useCancelPlanChange(orgId);
  const portal = useBillingPortal(orgId);
  const from = useBillingReturn(orgId);
  const returned = from ? RETURN_NOTES[from] : undefined;

  return (
    <>
      <PageHeader title="Billing" description="Your plan, payment and add-ons. Payments run on Stripe; card details never reach compeior." />
      {returned && <Alert tone={returned.tone} title={returned.title}>{returned.body}</Alert>}
      <QueryState query={sub} loadingLabel="Loading subscription">
        {(s) => (
          <>
            {from === "success" && role === "owner" && !readOnly && <CheckoutResult orgId={orgId} planName={s.plan.name} />}
            <section aria-labelledby="plan-title" className="grid gap-4 rounded-2xl border border-line bg-card p-5 tablet:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="flex items-start gap-3.5">
                  <span aria-hidden className="grid size-12 place-items-center rounded-[13px] bg-selected text-cobalt"><CreditCard className="size-6" /></span>
                  <div>
                    <p className="text-[0.86rem] text-steel">Current plan</p>
                    <h2 id="plan-title" className="text-[1.6rem] font-bold tracking-[-0.05em]">{s.plan.name}</h2>
                    <p className="text-steel">{fmtMoneyMinor(s.plan.price_minor, s.plan.currency)} / month · {
                      s.billing.state_reason === "trial_ended" ? "checks paused until you subscribe"
                        : s.billing.trial_ends_at ? `trial ends ${fmtDate(s.billing.trial_ends_at)}`
                        : `next reset ${fmtDate(s.next_reset)}`}</p>
                  </div>
                </div>
                <Badge tone={s.billing.state_reason === "trial_ended" ? "warning" : STATUS_TONE[s.status as keyof typeof STATUS_TONE] ?? "neutral"} data-testid="subscription-status">
                  {s.billing.state_reason === "trial_ended" ? "Trial ended" : s.status === "trialing" ? "Trial" : s.status.replace("_", " ")}
                </Badge>
              </div>
              {s.grace_until && (
                <Alert tone="warning" title={`Grace period until ${fmtDate(s.grace_until)}`}>Update the payment method in the billing portal to keep checks running.</Alert>
              )}
              {s.pending_change && (
                <Alert tone="info" title={`Change to ${s.pending_change.to_plan.name} scheduled for ${fmtDate(s.pending_change.effective_at)}`}>
                  <GatedButton role={role} action="changePlan" readOnly={readOnly} size="sm" variant="outline" className="mt-2"
                    disabled={cancel.isPending} onClick={() => cancel.mutate()}>Cancel scheduled change</GatedButton>
                </Alert>
              )}
              <div className="flex flex-wrap items-center gap-3" aria-label="Billing account">
                {!s.billing.has_provider_subscription && (s.billing.checkout_available && can(role, "manageBilling", readOnly) ? (
                  <Button asChild><Link href={checkoutHref(orgId, { plan: s.plan.code })} className="hover:no-underline">
                    {s.status === "canceled" ? "Subscribe again" : `Subscribe to ${s.plan.name}`}
                  </Link></Button>
                ) : (
                  <GatedButton role={role} action="manageBilling" readOnly={readOnly} disabled
                    disabledReason="Billing isn't set up on this server yet.">
                    {s.status === "canceled" ? "Subscribe again" : `Subscribe to ${s.plan.name}`}
                  </GatedButton>
                ))}
                {s.billing.portal_available && (
                  <GatedButton role={role} action="manageBilling" readOnly={readOnly} variant="outline"
                    disabled={portal.isPending} onClick={() => portal.mutate(undefined, { onError: (e) => toastError(e) })}>
                    Manage billing
                  </GatedButton>
                )}
                <span className="text-[0.86rem] text-steel">
                  {s.billing.checkout_available ? `${s.billing.test_mode ? "Stripe test mode: no real money is taken. " : ""}Invoices, payment method and cancellation are in the billing portal.` : "Billing isn't set up on this server yet."}
                </span>
              </div>
            </section>
            <section aria-labelledby="plans-title" className="grid gap-3">
              <h2 id="plans-title" className="text-[1.25rem] font-bold tracking-[-0.045em]">Plans and add-ons</h2>
              <PlanOptions orgId={orgId} current={s.plan} role={role} readOnly={readOnly} billing={s.billing} />
            </section>
          </>
        )}
      </QueryState>
    </>
  );
}
