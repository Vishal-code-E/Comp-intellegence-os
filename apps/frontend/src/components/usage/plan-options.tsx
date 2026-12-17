"use client";
import { Check } from "lucide-react";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { fmtDate, fmtInterval, fmtMoneyMinor } from "@/lib/format";
import { usePlanChangePreview, usePlans, useSchedulePlanChange } from "@/lib/queries";
import { can, type Role } from "@/lib/roles";
import { GatedButton } from "../role-gate";
import { QueryState } from "../query-state";
import { Alert } from "../ui/alert";
import { Badge } from "../ui/badge";
import { Button } from "../ui/button";
import { Card } from "../ui/card";
import { Dialog, DialogClose, DialogContent } from "../ui/dialog";

const CHECKOUT_STUB = "Checkout arrives with the billing integration.";

export function PlanOptions({ orgId, current, role, readOnly }: {
  orgId: string; current: Schemas["PlanDetail"]; role: Role; readOnly: boolean;
}) {
  const plans = usePlans();
  const preview = usePlanChangePreview(orgId);
  const schedule = useSchedulePlanChange(orgId);
  const [open, setOpen] = React.useState(false);
  const p = preview.data;

  return (
    <QueryState query={plans} loadingLabel="Loading plans">
      {(catalog) => (
        <div className="grid gap-4">
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {catalog.plans.map((plan) => {
              const isCurrent = plan.code === current.code;
              return (
                <Card key={plan.code} className="grid content-start gap-3 p-4" aria-label={`${plan.name} plan`}>
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold">{plan.name}</h3>
                    {isCurrent && <Badge tone="info">Current</Badge>}
                  </div>
                  <p className="text-2xl font-semibold">{fmtMoneyMinor(plan.price_minor, plan.currency)}<span className="text-sm font-normal text-muted-foreground"> / month</span></p>
                  <ul className="grid gap-1 text-sm">
                    <li>{plan.seats} seats · {plan.competitors} competitors</li>
                    <li>{plan.active_pages} active pages · {plan.checks_per_cycle.toLocaleString()} checks</li>
                    <li>Fastest: {fmtInterval(plan.min_interval_seconds).toLowerCase()}</li>
                    <li>{Math.round(plan.history_days / 30)} months history</li>
                    {plan.csv_export && <li className="flex items-center gap-1"><Check className="size-3.5" aria-hidden /> CSV export</li>}
                    {plan.white_label && <li className="flex items-center gap-1"><Check className="size-3.5" aria-hidden /> White label</li>}
                  </ul>
                  {!isCurrent && (
                    <GatedButton role={role} action="previewPlanChange" readOnly={readOnly} variant="outline" size="sm"
                      onClick={() => { setOpen(true); preview.mutate({ plan_code: plan.code }); }}>
                      Preview {plan.price_minor > current.price_minor ? "upgrade" : "change"}
                    </GatedButton>
                  )}
                </Card>
              );
            })}
          </div>
          <div className="grid gap-2">
            <h3 className="font-medium">Add-ons</h3>
            <ul className="grid gap-2 md:grid-cols-3">
              {catalog.addons.map((a) => (
                <li key={a.code}><Card className="flex items-center justify-between gap-3 p-3 text-sm">
                  <span>{a.name}<span className="block text-xs text-muted-foreground">+{a.units} {a.metric.replace(/_/g, " ")} · {fmtMoneyMinor(a.price_minor, a.currency)} / month</span></span>
                  <Button size="sm" variant="outline" disabled title={CHECKOUT_STUB} aria-describedby="checkout-stub">Add</Button>
                </Card></li>
              ))}
            </ul>
            <p id="checkout-stub" className="text-xs text-muted-foreground">{CHECKOUT_STUB} Page slots add pages only; they don&apos;t include extra checks.</p>
          </div>

          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent title={p ? `${p.kind === "upgrade" ? "Upgrade" : "Change"} to ${p.to_plan.name}` : "Plan change preview"}
              description={p?.kind === "downgrade" && p.effective_at ? `Takes effect at the end of this cycle, ${fmtDate(p.effective_at)}.` : undefined}>
              {preview.isPending && <p role="status">Calculating…</p>}
              {preview.isError && <Alert tone="danger" title="Preview failed">{(preview.error as Error).message}</Alert>}
              {p && (
                <div className="grid gap-3 text-sm">
                  <p>New limits: {p.limits.seats} seats, {p.limits.competitors} competitors, {p.limits.active_pages} pages, {(p.limits.checks_per_cycle ?? 0).toLocaleString()} checks.</p>
                  {p.outcome && (p.outcome.pause_watch_ids.length + p.outcome.suspend_member_ids.length + p.outcome.revoke_invite_ids.length + p.outcome.slow_watches.length > 0) ? (
                    <Alert tone="warning" title="Some things won't fit the new plan">
                      <ul className="list-disc pl-5">
                        {p.outcome.pause_watch_ids.length > 0 && <li>{p.outcome.pause_watch_ids.length} page(s) will be paused</li>}
                        {p.outcome.slow_watches.length > 0 && <li>{p.outcome.slow_watches.length} page(s) will be checked less often</li>}
                        {p.outcome.suspend_member_ids.length > 0 && <li>{p.outcome.suspend_member_ids.length} member(s) will be suspended (never deleted) with read access for {p.grace_days} days</li>}
                        {p.outcome.revoke_invite_ids.length > 0 && <li>{p.outcome.revoke_invite_ids.length} pending invite(s) will be revoked</li>}
                      </ul>
                      <details className="mt-2"><summary>How we choose</summary><ol className="mt-1 list-decimal pl-5">{p.rule.map((r) => <li key={r}>{r}</li>)}</ol></details>
                    </Alert>
                  ) : p.kind === "downgrade" ? <Alert tone="info" title="Everything fits the new plan" /> : null}
                  <div className="flex justify-end gap-2">
                    <DialogClose asChild><Button variant="outline">Close</Button></DialogClose>
                    {p.kind === "upgrade" ? (
                      <Button disabled title={CHECKOUT_STUB}>Continue to checkout</Button>
                    ) : (
                      <GatedButton role={role} action="changePlan" readOnly={readOnly} disabled={schedule.isPending || !can(role, "changePlan")}
                        onClick={() => schedule.mutate({ plan_code: p.to_plan.code }, { onSuccess: () => setOpen(false) })}>
                        Schedule change
                      </GatedButton>
                    )}
                  </div>
                  {p.kind === "upgrade" && <p className="text-xs text-muted-foreground">{CHECKOUT_STUB}</p>}
                </div>
              )}
            </DialogContent>
          </Dialog>
        </div>
      )}
    </QueryState>
  );
}
