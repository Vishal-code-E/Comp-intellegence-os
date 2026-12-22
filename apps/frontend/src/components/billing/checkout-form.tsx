"use client";
import { LockKeyhole, Minus, Plus } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { clampQuantity, MAX_ADDON_QUANTITY, orderLines, orderTotal, type Quantities } from "@/lib/checkout";
import { fmtDate, fmtInterval, fmtMoneyMinor } from "@/lib/format";
import { useCheckout } from "@/lib/queries";
import type { Role } from "@/lib/roles";
import { cn } from "@/lib/utils";
import { ErrorBlock } from "../query-state";
import { GatedButton } from "../role-gate";
import { Alert } from "../ui/alert";
import { Button } from "../ui/button";
import { Card } from "../ui/card";

/** Review the order, then pay on Stripe. No card field exists here: card
 * details are typed on Stripe's page and never reach compeior. */
export function CheckoutForm({ orgId, role, readOnly, catalog, subscription, initialPlan, initialAddon }: {
  orgId: string; role: Role; readOnly: boolean; catalog: Schemas["Catalog"]; subscription: Schemas["SubscriptionOut"];
  initialPlan?: string | null; initialAddon?: string | null;
}) {
  const { billing } = subscription;
  const checkout = useCheckout(orgId);
  const known = (code?: string | null) => catalog.plans.some((p) => p.code === code);
  const [planCode, setPlanCode] = React.useState(
    known(initialPlan) ? initialPlan! : known(subscription.plan.code) ? subscription.plan.code : catalog.plans[0]?.code);
  const [qty, setQty] = React.useState<Quantities>(
    initialAddon && catalog.addons.some((a) => a.code === initialAddon) ? { [initialAddon]: 1 } : {});
  const plan = catalog.plans.find((p) => p.code === planCode);
  if (!plan) return <Alert tone="warning" title="No plans are available right now" />;

  const lines = orderLines(plan, catalog.addons, qty);
  const total = fmtMoneyMinor(orderTotal(lines), plan.currency);
  const busy = checkout.isPending || checkout.isSuccess; // success: the browser is leaving
  const change = (code: string, n: number) => setQty((q) => ({ ...q, [code]: clampQuantity(n) }));
  const pay = () => checkout.mutate({
    plan_code: plan.code,
    addons: Object.fromEntries(Object.entries(qty).filter(([, n]) => n > 0)),
  });

  return (
    <div className="grid items-start gap-5 desk:grid-cols-[minmax(0,1fr)_340px]">
      <div className="grid min-w-0 gap-5">
        <fieldset disabled={busy} className="grid min-w-0 gap-3">
          <legend className="mb-3 text-[1.25rem] font-bold tracking-[-0.045em]">Plan</legend>
          <div className="grid gap-3 tablet:grid-cols-2">
            {catalog.plans.map((p) => (
              <label key={p.code} className={cn(
                "grid cursor-pointer gap-1.5 rounded-2xl border bg-card p-4 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-cobalt",
                p.code === plan.code ? "border-cobalt bg-selected" : "border-line hover:bg-hover")}>
                <span className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2.5 font-bold">
                    <input type="radio" name="plan" value={p.code} checked={p.code === plan.code}
                      onChange={() => setPlanCode(p.code)} className="size-4 accent-[var(--blue)]" />
                    {p.name}
                  </span>
                  <span className="whitespace-nowrap font-bold">{fmtMoneyMinor(p.price_minor, p.currency)}<span className="text-[0.84rem] font-normal text-steel"> / month</span></span>
                </span>
                <span className="text-[0.88rem] text-steel">
                  {p.seats} seat{p.seats === 1 ? "" : "s"}, {p.competitors} competitors, {p.active_pages} pages, {p.checks_per_cycle.toLocaleString()} checks. Fastest: {fmtInterval(p.min_interval_seconds).toLowerCase()}.
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset disabled={busy} className="grid min-w-0 gap-3">
          <legend className="mb-3 text-[1.25rem] font-bold tracking-[-0.045em]">Add-ons <span className="text-[0.93rem] font-normal tracking-normal text-steel">(optional)</span></legend>
          <Card className="divide-y divide-line">
            {catalog.addons.map((a) => {
              const n = qty[a.code] ?? 0;
              return (
                <div key={a.code} className="flex flex-wrap items-center justify-between gap-3 p-4">
                  <span className="font-bold">{a.name}<span className="block text-[0.88rem] font-normal text-steel">{fmtMoneyMinor(a.price_minor, a.currency)} / month each</span></span>
                  <span className="flex items-center gap-2" role="group" aria-label={`${a.name} quantity`}>
                    <Button type="button" variant="outline" size="icon" aria-label={`Remove one ${a.name}`} disabled={n === 0}
                      onClick={() => change(a.code, n - 1)}><Minus aria-hidden /></Button>
                    <output aria-live="polite" className="min-w-8 text-center font-bold">{n}</output>
                    <Button type="button" variant="outline" size="icon" aria-label={`Add one ${a.name}`} disabled={n >= MAX_ADDON_QUANTITY}
                      onClick={() => change(a.code, n + 1)}><Plus aria-hidden /></Button>
                  </span>
                </div>
              );
            })}
          </Card>
        </fieldset>
      </div>

      <section aria-labelledby="order-title" className="grid gap-4 rounded-2xl border border-line bg-card p-5 desk:sticky desk:top-5">
        <h2 id="order-title" className="text-[1.25rem] font-bold tracking-[-0.045em]">Order summary</h2>
        <dl className="grid gap-2 text-[0.93rem]">
          {lines.map((l) => (
            <div key={l.code} className="flex justify-between gap-4">
              <dt>{l.quantity > 1 ? `${l.quantity} × ` : ""}{l.name}</dt>
              <dd className="whitespace-nowrap">{fmtMoneyMinor(l.amount, plan.currency)}</dd>
            </div>
          ))}
          <div className="mt-1 flex justify-between gap-4 border-t border-line pt-3 text-[1.05rem] font-bold">
            <dt>Due today{billing.tax_added && <span className="block text-[0.84rem] font-normal text-steel">before tax</span>}</dt><dd data-testid="order-total">{total}</dd>
          </div>
        </dl>
        <p className="text-[0.88rem] text-steel">
          Renews at {total}{billing.tax_added ? " plus tax" : ""} every month until you cancel. You can cancel anytime from the billing portal and keep the plan until the end of the paid month.
          {billing.trial_ends_at && new Date(billing.trial_ends_at) > new Date() &&
            ` Your free trial runs until ${fmtDate(billing.trial_ends_at)}; subscribing now ends it and starts billing today.`}
        </p>
        {billing.tax_added && <p className="text-[0.88rem] text-steel">Stripe adds sales tax or VAT for your billing address, if it applies, and shows it before you pay.</p>}
        {billing.test_mode && <Alert tone="warning" title="Test mode: no real payment is taken">Use one of Stripe&apos;s test cards, never a real one.</Alert>}
        {checkout.isError && <ErrorBlock error={checkout.error} />}
        <GatedButton role={role} action="manageBilling" readOnly={readOnly} size="lg" className="w-full" onClick={pay}
          disabled={!billing.checkout_available || busy} aria-busy={busy}
          disabledReason={billing.checkout_available ? null : "Billing isn't set up on this server yet."}>
          <LockKeyhole aria-hidden />{busy ? "Opening Stripe…" : "Continue to payment"}
        </GatedButton>
        {!billing.checkout_available && <p className="text-[0.88rem] text-steel">Billing isn&apos;t set up on this server yet.</p>}
        {role !== "owner" && <p className="text-[0.88rem] text-steel">Only an owner of this workspace can pay.</p>}
        <p className="text-[0.84rem] text-steel">
          See the <Link href="/terms" className="font-bold underline">Terms</Link> and <Link href="/refunds" className="font-bold underline">Refund Policy</Link>. You pay on checkout.stripe.com. compeior never sees or stores your card number, and will never ask for it by email or chat.
        </p>
      </section>
    </div>
  );
}
