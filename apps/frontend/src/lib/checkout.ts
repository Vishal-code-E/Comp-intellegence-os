import type { Schemas } from "./api/client";

export const MAX_ADDON_QUANTITY = 50;

export type Quantities = Record<string, number>;

/** Keep a quantity within what the API accepts (0 leaves the add-on out). */
export function clampQuantity(value: number): number {
  return Number.isFinite(value) ? Math.min(MAX_ADDON_QUANTITY, Math.max(0, Math.trunc(value))) : 0;
}

export type OrderLine = { code: string; name: string; quantity: number; amount: number };

/** The order as shown before payment. The API and Stripe price it again from
 * their own records; this total is never sent. */
export function orderLines(plan: Schemas["PlanDetail"], addons: Schemas["AddonDetail"][], qty: Quantities): OrderLine[] {
  return [
    { code: plan.code, name: `${plan.name} plan`, quantity: 1, amount: plan.price_minor },
    ...addons.filter((a) => (qty[a.code] ?? 0) > 0)
      .map((a) => ({ code: a.code, name: a.name, quantity: qty[a.code], amount: a.price_minor * qty[a.code] })),
  ];
}

export function orderTotal(lines: OrderLine[]): number {
  return lines.reduce((sum, l) => sum + l.amount, 0);
}

/** Link to the checkout page with a plan or add-on already chosen. */
export function checkoutHref(orgId: string, choice: { plan?: string; addon?: string } = {}): string {
  const q = new URLSearchParams();
  if (choice.plan) q.set("plan", choice.plan);
  if (choice.addon) q.set("addon", choice.addon);
  return `/orgs/${orgId}/billing/checkout${q.size ? `?${q}` : ""}`;
}
