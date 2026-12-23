import { ApiError } from "./api/client";

type Explanation = { title: string; detail: string };

/** Plain explanations for URL validation and collection-policy failures
 * (MON-01). There is never a "bypass" option: if a site says no, we stop. */
const URL_REASONS: Record<string, Explanation> = {
  invalid_url: { title: "That doesn't look like a web address", detail: "Enter a full address such as https://example.com/pricing." },
  unsafe_scheme: { title: "Only web pages can be monitored", detail: "Use an address that starts with https:// (or http://)." },
  credentials_in_url: { title: "Remove the username or password from the address", detail: "We only monitor public pages and never store login details." },
  invalid_host: { title: "The site name isn't valid", detail: "Check the spelling of the domain." },
  invalid_port: { title: "The port in the address isn't valid", detail: "Remove the :port part of the address." },
  non_default_port: { title: "Addresses with a custom port aren't supported", detail: "Public pages are served on the standard ports; remove the :port part." },
  blocked_hostname: { title: "This address points to a private or internal host", detail: "For safety we only fetch public internet addresses." },
  non_public_address: { title: "This site resolves to a private network address", detail: "For safety we only fetch pages on the public internet." },
  dns_failure: { title: "We couldn't find that site", detail: "The domain didn't resolve. Check the spelling, or try again later." },
  source_disallowed: { title: "The site's robots.txt doesn't allow monitoring this page", detail: "We respect the site's crawling rules, so this page can't be added. Try another public page, such as the main pricing page." },
  source_blocked: { title: "The site blocks automated access to this page", detail: "It answered with a challenge or an access denial. We don't work around blocking, so this page can't be monitored." },
  source_unsupported: { title: "This page can't be monitored", detail: "It needs a login or returns content we can't read (for example a file download)." },
  source_pending: { title: "The site's policy couldn't be checked yet", detail: "Try again in a few minutes." },
  source_paused: { title: "Collection from this page is paused by our operators", detail: "It will resume automatically; no action is needed." },
};

const DISCOVERY_REASONS: Record<string, Explanation> = {
  competitor_changed: { title: "The competitor changed during the search", detail: "Its website or status was edited. Search again." },
  discovery_timeout: { title: "The search took too long", detail: "The site answered slowly. Try again, or enter page addresses yourself." },
  discovery_lost: { title: "The search was interrupted", detail: "Try again in a moment." },
  discovery_queue_unavailable: { title: "Page discovery is temporarily unavailable", detail: "Enter page addresses yourself, or try again later." },
  request_budget_exhausted: { title: "We checked as many pages as one search allows", detail: "These are the best matches found. Enter any missing page yourself." },
  discovery_deadline_reached: { title: "The search reached its time limit", detail: "These are the matches found so far. Enter any missing page yourself." },
};

/** Why a discovery job failed or stopped early (job ``reason``). */
export function explainDiscovery(reason: string | null | undefined): Explanation | null {
  if (!reason) return null;
  return DISCOVERY_REASONS[reason] ?? URL_REASONS[reason] ?? URL_REASONS[`source_${reason}`]
    ?? { title: "The site couldn't be searched", detail: `Reason: ${reason.replace(/_/g, " ")}.` };
}

const POLICY_REASONS: Record<string, string> = {
  disallowed: "The site's robots.txt doesn't allow monitoring this page.",
  blocked: "The site blocks automated access (challenge or access denied). We don't bypass blocking.",
  unsupported: "The page needs a login or isn't a readable web page.",
  paused: "Collection is paused by our operators.",
  pending: "The site's policy hasn't been checked yet.",
};

export function explainPolicy(status: string, reason?: string | null): string {
  const base = POLICY_REASONS[status] ?? `Policy status: ${status}.`;
  return reason && status !== "paused" ? `${base} (${reason})` : reason && status === "paused" ? reason : base;
}

const LIMITS: Record<string, string> = {
  seats: "seats",
  competitors: "competitors",
  active_pages: "active pages",
  checks_per_cycle: "checks this cycle",
};

export function explainError(err: unknown): Explanation {
  if (!(err instanceof ApiError)) return { title: "Something went wrong", detail: String(err) };
  const url = URL_REASONS[err.code];
  if (url) return url;
  const d = (err.details ?? {}) as Record<string, unknown>;
  if (err.code.endsWith("_limit_reached")) {
    const what = LIMITS[String(d.metric)] ?? String(d.metric);
    return {
      title: `Your plan's limit for ${what} is reached`,
      detail: `Limit ${d.limit}, in use ${d.current}. Free one up, or upgrade or add capacity under Billing.`,
    };
  }
  switch (err.code) {
    case "interval_below_plan_minimum":
      return { title: "That schedule is faster than your plan allows", detail: `The fastest schedule on your plan is every ${Math.round(Number(d.limit) / 3600)} hours.` };
    case "projected_checks_exceed_allowance": {
      const addon = (d.addon ?? {}) as Record<string, unknown>;
      return {
        title: "This schedule would use more checks than your plan includes",
        detail: `It projects ${d.requested} checks per cycle against an allowance of ${d.limit} (short by ${d.shortfall}). Use a longer interval, fewer pages, or ${addon.packs_needed ?? "a"} checks add-on pack(s).`,
      };
    }
    case "quota_exhausted":
      return { title: "No checks left this cycle", detail: `All ${d.limit} checks are used. Checks resume at the next reset; you can still read everything.` };
    case "competitor_website_required":
      return { title: "Add the competitor's website first", detail: "Discovery starts from the website's home page." };
    case "competitor_archived":
      return { title: "This competitor is archived", detail: "Restore it before finding pages." };
    case "billing_paused":
      return { title: "New checks are paused by billing", detail: err.message };
    case "billing_not_configured":
    case "price_not_configured":
    case "billing_mode_mismatch":
      return { title: "Payments aren't available yet", detail: "Billing isn't fully set up on this server. Nothing was charged." };
    case "billing_provider_unavailable":
      return { title: "Stripe can't be reached right now", detail: "Try again in a minute. Trying again is safe: you won't be charged twice." };
    case "billing_provider_error":
      return { title: "Stripe couldn't complete that", detail: "Your plan hasn't changed. Try again, or contact support with the request ID." };
    case "card_declined":
      return { title: "Your card was declined", detail: "Nothing changed. Update the card under Manage billing, or ask your bank, then try again." };
    case "change_already_submitted":
      return { title: "That purchase already went through", detail: "The first try reached Stripe, so it wasn't sent again. Your plan is being refreshed." };
    case "checkout_already_paid":
      return { title: "This workspace was just paid for", detail: "Another checkout was completed, so a second one wasn't started. You were charged once." };
    case "subscription_exists":
      return { title: "This workspace already has a subscription", detail: "Change the plan or buy add-ons under Billing instead." };
    case "plan_not_available":
      return { title: "That plan is no longer sold", detail: "Reload the page to see the current plans." };
    case "payment_disputed":
      return { title: "A payment is disputed", detail: "Purchases are on hold until it is resolved. Contact support." };
    case "unsafe_payment_page":
      return { title: "We stopped before opening the payment page", detail: err.message };
    case "trial_limit_reached":
      return { title: "You already have a workspace on a free trial", detail: "Subscribe it under Billing before you create another." };
    case "discovery_queue_unavailable":
      return DISCOVERY_REASONS.discovery_queue_unavailable;
    case "saved_limit_reached":
      return { title: "Your saved list is full", detail: err.message };
    case "duplicate_watch":
      return { title: "You already monitor this page", detail: "Each page can be watched once per page type in a workspace." };
    case "watch_blocked":
    case "source_not_approved":
    case "watch_not_checkable":
      return { title: "This page can't be checked right now", detail: err.message };
    case "duplicate_check":
      return { title: "That check was already processed", detail: "Refresh to see its result." };
    case "invite_exists":
      return { title: "There's already a pending invite for that email", detail: "Revoke it first to send a new one." };
    case "already_member":
      return { title: "That person is already a member", detail: "" };
    case "email_taken":
      return { title: "An account with that email already exists", detail: "Sign in instead." };
    case "last_owner":
      return { title: "A workspace needs at least one owner", detail: "Make someone else an owner first." };
    case "invalid_credentials":
      return { title: "Email or password is incorrect", detail: "" };
    case "invalid_token":
      return { title: "This link doesn't work anymore", detail: "It may have expired or been used already. Ask for a new one." };
    case "confirmation_mismatch":
      return { title: "The confirmation doesn't match", detail: err.message };
    case "sole_owner": {
      const names = ((d.workspaces ?? []) as { org_name?: string }[]).map((w) => w.org_name).filter(Boolean).join(", ");
      return { title: "Some workspaces would be left without an owner", detail: `Make someone else an owner of ${names || "them"} under Team & invites, or delete those workspaces first.` };
    }
    case "subscription_active":
      return { title: "Cancel the subscription first", detail: `${err.message}. Open Billing, then Manage subscription.` };
    case "email_not_verified":
      return { title: "Verify your email first", detail: "Use the link we sent you, then try again." };
    case "staff_only":
      return { title: "The operator console is for platform staff", detail: "" };
    case "rate_limited":
      return { title: "Too many requests", detail: "Please wait a moment and try again." };
    case "assistant_busy":
      return { title: "The assistant is busy", detail: "Try again in a minute." };
    case "assistant_unavailable":
      return { title: "The assistant isn't available right now", detail: "Try again shortly. Pasting a pricing link still works." };
    case "assistant_failed":
      return { title: "The assistant couldn't answer that", detail: "Try rephrasing the question." };
    case "assistant_disabled":
      return { title: "The assistant isn't set up on this server", detail: "Paste a pricing link, a name or pricing text to analyze it." };
    case "unauthenticated":
      return { title: "Your session has ended", detail: "Sign in again to continue." };
    case "forbidden":
      return { title: "Your role can't do that", detail: err.message };
    case "membership_suspended":
      return { title: "Your membership is suspended", detail: err.message };
    case "validation_error": {
      const items = Array.isArray(err.details) ? (err.details as { loc?: unknown[]; message?: string }[]) : [];
      return { title: "Please check the form", detail: items.map((i) => `${(i.loc ?? []).slice(1).join(".")}: ${i.message}`).join("; ") || err.message };
    }
    default:
      return { title: err.message || "Request failed", detail: "" };
  }
}
