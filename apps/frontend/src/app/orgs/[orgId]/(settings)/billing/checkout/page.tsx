"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { CheckoutForm } from "@/components/billing/checkout-form";
import { LoadingBlock, QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Alert } from "@/components/ui/alert";
import { usePlans, useSubscription } from "@/lib/queries";

function Checkout() {
  const { orgId, role, readOnly } = useOrgCtx();
  const params = useSearchParams();
  const sub = useSubscription(orgId);
  const plans = usePlans();
  const back = <Link href={`/orgs/${orgId}/billing`} className="font-bold text-cobalt">Back to billing</Link>;

  return (
    <>
      <PageHeader title="Checkout" description="Review your order, then pay securely on Stripe." actions={back} />
      <QueryState query={sub} loadingLabel="Loading subscription">
        {(s) => s.billing.has_provider_subscription ? (
          <Alert tone="info" title={`This workspace is already subscribed to ${s.plan.name}`}>
            Change the plan or buy add-ons under <Link href={`/orgs/${orgId}/billing`} className="font-bold underline">Billing</Link>, so you never pay twice.
          </Alert>
        ) : (
          <QueryState query={plans} loadingLabel="Loading plans">
            {(catalog) => (
              <CheckoutForm orgId={orgId} role={role} readOnly={readOnly} catalog={catalog} subscription={s}
                initialPlan={params.get("plan")} initialAddon={params.get("addon")} />
            )}
          </QueryState>
        )}
      </QueryState>
    </>
  );
}

export default function CheckoutPage() {
  return <React.Suspense fallback={<LoadingBlock />}><Checkout /></React.Suspense>;
}
