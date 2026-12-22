"use client";
import type { Schemas } from "@/lib/api/client";
import Link from "next/link";
import { fmtDate } from "@/lib/format";
import { useBillingPortal, useSubscription } from "@/lib/queries";
import type { Role } from "@/lib/roles";
import { toastError } from "@/lib/toast";
import { GatedButton } from "../role-gate";
import { Alert } from "../ui/alert";

type Billing = Schemas["BillingInfo"];

/** The trial banner appears this many days before the trial ends. */
const TRIAL_NOTICE_DAYS = 7;

function trialEndsSoon(billing: Billing) {
  return !!billing.trial_ends_at && new Date(billing.trial_ends_at).getTime() - Date.now() < TRIAL_NOTICE_DAYS * 86_400_000;
}

/** Payment grace and billing pauses, shown on every workspace page. Reads
 * always stay available; only new checks pause. */
export function BillingBanner({ billing, orgId, role, readOnly }: {
  billing: Billing; orgId: string; role: Role; readOnly: boolean;
}) {
  const portal = useBillingPortal(orgId);
  const subscribe = role === "owner"
    ? <> <Link href={`/orgs/${orgId}/billing`} className="font-bold underline">Choose a plan</Link></>
    : " Ask an owner to choose a plan.";
  if (billing.state === "ok" && trialEndsSoon(billing)) {
    return (
      <Alert tone="info" title={`Your trial ends ${fmtDate(billing.trial_ends_at)}`} className="sm-no-print">
        New checks pause then unless the workspace subscribes. Your feed, evidence and team stay available.{subscribe}
      </Alert>
    );
  }
  if (billing.state === "paused" && billing.state_reason === "trial_ended") {
    return (
      <Alert tone="warning" title="Your trial has ended" className="sm-no-print">
        New checks are paused. Nothing has been deleted, and monitoring resumes when the workspace subscribes.{subscribe}
      </Alert>
    );
  }
  if (billing.state === "ok" && !billing.cancel_at_period_end) return null;
  const fix = billing.portal_available ? (
    <GatedButton role={role} action="manageBilling" readOnly={readOnly} size="sm" variant="outline" className="mt-2"
      disabled={portal.isPending} onClick={() => portal.mutate(undefined, { onError: (e) => toastError(e) })}>
      Update payment method
    </GatedButton>
  ) : null;
  if (billing.state === "grace") {
    return (
      <Alert tone="warning" title="A payment failed" className="sm-no-print">
        Checks keep running until <strong>{fmtDate(billing.payment_grace_until)}</strong>. After that new checks pause until
        the invoice is paid; your feed, evidence and team stay available. {role !== "owner" && "Ask an owner to update the payment method."}
        {fix}
      </Alert>
    );
  }
  if (billing.state === "paused" && billing.state_reason === "payment_disputed") {
    return (
      <Alert tone="danger" title="New checks are paused" className="sm-no-print">
        A payment was disputed with the bank. Nothing has been deleted.{" "}
        <Link href="/contact" className="font-bold underline">Contact support</Link> to resolve it.
      </Alert>
    );
  }
  if (billing.state === "paused") {
    return (
      <Alert tone="danger" title="New checks are paused" className="sm-no-print">
        {billing.state_message ?? "Checks are paused by billing."} Nothing has been deleted.
        {billing.state_reason === "subscription_canceled"
          ? " An owner can subscribe again under Billing."
          : role !== "owner" ? " Ask an owner to update the payment method." : null}
        {billing.state_reason !== "subscription_canceled" && fix}
      </Alert>
    );
  }
  return (
    <Alert tone="info" title="The subscription ends at the end of this cycle" className="sm-no-print">
      After that new checks pause; your data is kept. An owner can resume it from the billing portal.
      {fix}
    </Alert>
  );
}

/** Loads the subscription for the org shell; renders nothing while loading. */
export function OrgBillingBanner({ orgId, role, readOnly }: { orgId: string; role: Role; readOnly: boolean }) {
  const sub = useSubscription(orgId);
  if (!sub.data) return null;
  return <BillingBanner billing={sub.data.billing} orgId={orgId} role={role} readOnly={readOnly} />;
}
