import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as React from "react";
import { ApiError, type Schemas } from "@/lib/api/client";
import { checkoutHref, clampQuantity } from "@/lib/checkout";
import { PurchaseKeys } from "@/lib/queries";
import { CheckoutForm } from "../billing/checkout-form";
import { CheckoutResult } from "../billing/checkout-result";

const post = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api/client", async (original) => ({
  ...(await original<typeof import("@/lib/api/client")>()),
  api: { POST: post, GET: vi.fn(), DELETE: vi.fn() },
}));

const plan = (code: string, name: string, price_minor: number) => ({
  code, version: 1, name, price_minor, currency: "USD", seats: 1, competitors: 3, active_pages: 15, checks_per_cycle: 450,
  min_interval_seconds: 86400, history_days: 90, weekly_digest: true, csv_export: false, white_label: false,
  browser_seconds_per_cycle: 1080,
}) as Schemas["PlanDetail"];
const catalog = {
  plans: [plan("starter", "Starter", 1900), plan("growth", "Growth", 4900)],
  addons: [{ code: "extra_seat", version: 1, name: "Extra seat", metric: "seats", units: 1, price_minor: 300, currency: "USD" }],
} as Schemas["Catalog"];
const subscription = {
  plan: catalog.plans[0],
  billing: { checkout_available: true, has_provider_subscription: false, trial_ends_at: "2099-01-01T00:00:00Z" },
} as Schemas["SubscriptionOut"];

function show(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
}
const form = (props: Partial<React.ComponentProps<typeof CheckoutForm>> = {}) =>
  show(<CheckoutForm orgId="o" role="owner" readOnly={false} catalog={catalog} subscription={subscription} {...props} />);
const answer = (status: number, body: unknown) => ({
  response: new Response(null, { status, headers: { "x-request-id": "rid-1" } }), ...(status < 400 ? { data: body } : { error: body }),
});

beforeEach(() => post.mockReset());

describe("CheckoutForm", () => {
  it("starts from the link and totals the order", async () => {
    form({ initialPlan: "growth", initialAddon: "extra_seat" });
    expect(screen.getByRole("radio", { name: /Growth/ })).toBeChecked();
    expect(screen.getByTestId("order-total")).toHaveTextContent("$52.00");
    await userEvent.click(screen.getByRole("button", { name: "Add one Extra seat" }));
    expect(screen.getByTestId("order-total")).toHaveTextContent("$55.00");
    expect(screen.getByText(/subscribing now ends it and starts billing today/)).toBeInTheDocument();
  });

  it("ignores plans and add-ons in the link that don't exist", () => {
    form({ initialPlan: "free-forever", initialAddon: "x" });
    expect(screen.getByRole("radio", { name: /Starter/ })).toBeChecked();
    expect(screen.getByTestId("order-total")).toHaveTextContent("$19.00");
  });

  it("sends codes and quantities, never a price, and has no card field", async () => {
    post.mockResolvedValue(answer(409, { code: "checkout_already_paid", message: "x" }));
    const { container } = form({ initialPlan: "growth", initialAddon: "extra_seat" });
    expect(container.querySelectorAll("input:not([type=radio])")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Continue to payment" }));
    expect(post.mock.calls[0][1].body).toEqual({ plan_code: "growth", addons: { extra_seat: 1 } });
    expect(await screen.findByRole("alert")).toHaveTextContent(/just paid for.*charged once/);
  });

  it("explains a failure with its request ID and keeps the same key for the retry", async () => {
    post.mockResolvedValue(answer(503, { code: "billing_provider_unavailable", message: "x", request_id: "rid-1" }));
    form();
    const pay = screen.getByRole("button", { name: "Continue to payment" });
    await userEvent.click(pay);
    expect(await screen.findByRole("alert")).toHaveTextContent(/won't be charged twice.*Request ID: rid-1/);
    await userEvent.click(pay);
    const keys = post.mock.calls.map((c) => c[1].headers["Idempotency-Key"]);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("refuses to open a payment page that is not Stripe's", async () => {
    post.mockResolvedValue(answer(202, { status: "redirect", checkout_url: "https://checkout-stripe.com/pay" }));
    form();
    await userEvent.click(screen.getByRole("button", { name: "Continue to payment" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("We stopped before opening the payment page");
  });

  it("warns in test mode only, and says when tax comes on top", () => {
    const billing = { ...subscription.billing, test_mode: true };
    const { unmount } = form({ subscription: { ...subscription, billing } });
    expect(screen.getByText("Test mode: no real payment is taken")).toBeInTheDocument();
    expect(screen.queryByText("before tax")).not.toBeInTheDocument();
    unmount();
    form({ subscription: { ...subscription, billing: { ...billing, test_mode: false, tax_added: true } } });
    expect(screen.queryByText(/Test mode/)).not.toBeInTheDocument();
    expect(screen.getByText("before tax")).toBeInTheDocument();
    expect(screen.getByText(/Renews at \$19\.00 plus tax every month/)).toBeInTheDocument();
  });

  it("lets only the owner pay", () => {
    form({ role: "admin" });
    expect(screen.getByRole("button", { name: "Continue to payment" })).toBeDisabled();
  });
});

describe("CheckoutResult", () => {
  const result = () => show(<CheckoutResult orgId="o" planName="Growth" everyMs={1} />);

  it("claims a payment only once the server confirms it", async () => {
    post.mockResolvedValueOnce(answer(200, { status: "processing" })).mockResolvedValue(answer(200, { status: "complete" }));
    result();
    expect(screen.getByText(/Confirming your payment/)).toBeInTheDocument();
    expect(await screen.findByText(/Payment confirmed/)).toBeInTheDocument();
  });

  it("says nothing was charged when the return address was opened by hand", async () => {
    post.mockResolvedValue(answer(200, { status: "none" }));
    result();
    expect(await screen.findByText("No payment was made")).toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("gives up after a while without inviting a second payment", async () => {
    post.mockResolvedValue(answer(503, { code: "billing_provider_unavailable", message: "x" }));
    result();
    expect(await screen.findByText(/don't pay again/)).toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(10);
    expect(screen.getByRole("button", { name: "Check again" })).toBeEnabled();
  });
});

describe("PurchaseKeys", () => {
  it("reuses a key while the outcome is unknown and renews it after a definite answer", async () => {
    const keys = new PurchaseKeys();
    const used: string[] = [];
    const fail = (status: number) => (key: string) => { used.push(key); return Promise.reject(new ApiError(status, "x", "x", null)); };
    await keys.run({ code: "a" }, fail(0)).catch(() => {});
    await keys.run({ code: "a" }, fail(402)).catch(() => {});
    await keys.run({ code: "a" }, async (key) => used.push(key));
    await keys.run({ code: "b" }, async (key) => used.push(key));
    expect(used[1]).toBe(used[0]);
    expect(new Set(used).size).toBe(3);
  });
});

it("builds checkout links and bounds quantities", () => {
  expect(checkoutHref("o")).toBe("/orgs/o/billing/checkout");
  expect(checkoutHref("o", { plan: "growth", addon: "extra_seat" })).toBe("/orgs/o/billing/checkout?plan=growth&addon=extra_seat");
  expect([clampQuantity(-1), clampQuantity(3.7), clampQuantity(99), clampQuantity(NaN)]).toEqual([0, 3, 50, 0]);
});
