import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { isSafeRedirect } from "@/lib/queries";
import { BillingBanner } from "../usage/billing-banner";
import { PlanOptions } from "../usage/plan-options";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const OK: Schemas["BillingInfo"] = {
  provider: "stripe", checkout_available: true, has_provider_subscription: true, portal_available: true,
  state: "ok", state_reason: null, state_message: null, payment_failed_at: null, payment_grace_until: null,
  cancel_at_period_end: false, trial_ends_at: null,
};

function withClient(ui: React.ReactNode, data?: Record<string, unknown>) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (data) qc.setQueryData(["plans"], data);
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("BillingBanner", () => {
  it("shows nothing while billing is in good standing", () => {
    const { container } = withClient(<BillingBanner billing={OK} orgId="o" role="owner" readOnly={false} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("explains the grace period and lets only the owner fix the card", () => {
    const grace = { ...OK, state: "grace" as const, state_reason: "payment_failed", payment_grace_until: "2026-12-24T12:00:00Z" };
    withClient(<BillingBanner billing={grace} orgId="o" role="admin" readOnly={false} />);
    expect(screen.getByText("A payment failed")).toBeInTheDocument();
    expect(screen.getByText(/Checks keep running until/)).toBeInTheDocument();
    expect(screen.getByText(/Ask an owner/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Update payment method" })).toBeDisabled();
  });

  it("says checks are paused and nothing was deleted", () => {
    const paused = { ...OK, state: "paused" as const, state_reason: "payment_overdue",
      state_message: "Checks are paused because a payment is overdue. Your data and history are kept." };
    withClient(<BillingBanner billing={paused} orgId="o" role="owner" readOnly={false} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/New checks are paused.*Nothing has been deleted/);
    expect(screen.getByRole("button", { name: "Update payment method" })).toBeEnabled();
  });
});

describe("BillingBanner for trials", () => {
  const inDays = (n: number) => new Date(Date.now() + n * 86_400_000).toISOString();

  it("appears only in the last week of a trial", () => {
    const { unmount } = withClient(<BillingBanner billing={{ ...OK, trial_ends_at: inDays(20) }} orgId="o" role="owner" readOnly={false} />);
    expect(screen.queryByText(/Your trial ends/)).toBeNull();
    unmount();
    withClient(<BillingBanner billing={{ ...OK, trial_ends_at: inDays(3) }} orgId="o" role="owner" readOnly={false} />);
    expect(screen.getByText(/Your trial ends/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Choose a plan" })).toHaveAttribute("href", "/orgs/o/billing");
  });

  it("says what an ended trial means and who can fix it", () => {
    const ended = { ...OK, state: "paused" as const, state_reason: "trial_ended", state_message: "x" };
    withClient(<BillingBanner billing={ended} orgId="o" role="viewer" readOnly={false} />);
    expect(screen.getByText("Your trial has ended")).toBeInTheDocument();
    expect(screen.getByText(/Nothing has been deleted.*Ask an owner to choose a plan/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("isSafeRedirect", () => {
  it.each([
    ["https://checkout.stripe.com/c/pay/cs_test_1", true],
    ["https://billing.stripe.com/p/session/test_1", true],
    ["https://invoice.stripe.com/i/acct_1/test_1", true],
    ["http://localhost:3000/orgs/x/usage", true],
    ["https://checkout-stripe.com/c/pay/cs_test_1", false],
    ["https://stripe.com.evil.example/pay", false],
    ["https://checkout.stripe.com@evil.example/pay", false],
    ["http://checkout.stripe.com/c/pay/cs_test_1", false],
    ["http://evil.example/pay", false],
    ["javascript:alert(1)", false],
    ["not a url", false],
  ])("%s -> %s", (url, ok) => expect(isSafeRedirect(url)).toBe(ok));
});

describe("PlanOptions add-ons", () => {
  const catalog = {
    plans: [],
    addons: [{ code: "extra_seat", version: 1, name: "Extra seat", metric: "seats", units: 1, price_minor: 300, currency: "USD" }],
  };
  const current = { code: "starter", version: 1, name: "Starter", price_minor: 1900, currency: "USD", seats: 1,
    competitors: 3, active_pages: 15, checks_per_cycle: 450, min_interval_seconds: 86400, history_days: 90,
    weekly_digest: true, csv_export: false, white_label: false, browser_seconds_per_cycle: 1080 } as Schemas["PlanDetail"];

  it("is a real purchase for the owner when billing is configured", () => {
    withClient(<PlanOptions orgId="o" current={current} role="owner" readOnly={false} billing={OK} />, catalog);
    expect(screen.getByRole("button", { name: "Add Extra seat" })).toBeEnabled();
    expect(screen.getByText(/prorated for the rest of this cycle/)).toBeInTheDocument();
  });

  it("is disabled with the reason when billing is not configured, and for non-owners", () => {
    const off = { ...OK, provider: null, checkout_available: false, has_provider_subscription: false };
    const { unmount } = withClient(<PlanOptions orgId="o" current={current} role="owner" readOnly={false} billing={off} />, catalog);
    expect(screen.getByRole("button", { name: "Add Extra seat" })).toBeDisabled();
    expect(screen.getAllByText(/isn't set up on this server/).length).toBeGreaterThan(0);
    unmount();
    withClient(<PlanOptions orgId="o" current={current} role="admin" readOnly={false} billing={OK} />, catalog);
    expect(screen.getByRole("button", { name: "Add Extra seat" })).toBeDisabled();
  });
});
