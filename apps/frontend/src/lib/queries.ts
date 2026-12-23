"use client";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { api, ApiError, type Schemas, setCsrfToken, unwrap } from "./api/client";
import type { paths } from "./api/schema";

export type EventFilters = NonNullable<
  paths["/v1/orgs/{org_id}/events"]["get"]["parameters"]["query"]
>;

export const keys = {
  me: ["me"] as const,
  org: (id: string) => ["org", id] as const,
  usage: (id: string) => ["org", id, "usage"] as const,
  subscription: (id: string) => ["org", id, "subscription"] as const,
  competitors: (id: string) => ["org", id, "competitors"] as const,
  watches: (id: string) => ["org", id, "watches"] as const,
  members: (id: string) => ["org", id, "members"] as const,
  invites: (id: string) => ["org", id, "invites"] as const,
  events: (id: string, f: EventFilters) => ["org", id, "events", f] as const,
  event: (id: string, eid: string) => ["org", id, "event", eid] as const,
  plans: ["plans"] as const,
  console: (days: number) => ["admin", "console", days] as const,
  summary: (id: string, days: number) => ["org", id, "summary", days] as const,
  saved: (id: string) => ["org", id, "saved"] as const,
  savedIds: (id: string) => ["org", id, "saved", "ids"] as const,
  audit: (id: string, action: string) => ["org", id, "audit", action] as const,
  watch: (id: string, wid: string) => ["org", id, "watch", wid] as const,
  discovery: (id: string, cid: string, job: string | null) => ["org", id, "discovery", cid, job] as const,
  notifications: (id: string) => ["org", id, "notifications"] as const,
  assistant: (id: string) => ["org", id, "assistant"] as const,
  inbox: (id: string) => ["org", id, "inbox"] as const,
};

const path = (org_id: string) => ({ params: { path: { org_id } } });

// ------------------------------------------------------------- session

export function useMe() {
  return useQuery({
    queryKey: keys.me,
    queryFn: async () => {
      const me = await unwrap(api.GET("/v1/auth/me"));
      setCsrfToken(me.csrf_token);
      return me;
    },
    staleTime: 60_000,
    retry: (n, err) => !(err instanceof ApiError && err.status === 401) && n < 2,
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["LoginIn"]) => unwrap(api.POST("/v1/auth/login", { body })),
    meta: { silent: true }, // shown inline on the form
    onSuccess: (me) => {
      setCsrfToken(me.csrf_token);
      qc.clear();
      qc.setQueryData(keys.me, me);
    },
  });
}

export function useRegister() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["RegisterIn"]) => unwrap(api.POST("/v1/auth/register", { body })),
    meta: { silent: true },
    onSuccess: (me) => {
      // Registration signs the user in.
      setCsrfToken(me.csrf_token);
      qc.clear();
      qc.setQueryData(keys.me, me);
    },
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/v1/auth/logout")),
    onSettled: () => {
      setCsrfToken(null);
      qc.clear();
    },
  });
}

// ---------------------------------------------------------------- orgs

export function useOrg(orgId: string) {
  return useQuery({ queryKey: keys.org(orgId), queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}", path(orgId))) });
}

export function useUpdateOrg(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["OrgUpdate"]) => unwrap(api.PATCH("/v1/orgs/{org_id}", { ...path(orgId), body })),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.me });
      qc.invalidateQueries({ queryKey: keys.org(orgId) });
    },
  });
}

/** The signed-in member's own email choices in this workspace. */
export function useNotifications(orgId: string) {
  return useQuery({
    queryKey: keys.notifications(orgId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/notifications", path(orgId))),
  });
}

export function useUpdateNotifications(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["NotificationPrefsUpdate"]) =>
      unwrap(api.PATCH("/v1/orgs/{org_id}/notifications", { ...path(orgId), body })),
    onSuccess: (prefs) => qc.setQueryData(keys.notifications(orgId), prefs),
  });
}

export function useUpdateProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["ProfileUpdate"]) => unwrap(api.PATCH("/v1/auth/me", { body })),
    onSuccess: (me) => {
      qc.setQueryData(keys.me, me);
      qc.invalidateQueries({ queryKey: ["org"] });
    },
  });
}

// ------------------------------------------------------ account lifecycle

export function useForgotPassword() {
  return useMutation({
    mutationFn: (email: string) => unwrap(api.POST("/v1/auth/password/forgot", { body: { email } })),
    meta: { silent: true },
  });
}

export function useResetPassword() {
  return useMutation({
    mutationFn: (body: Schemas["PasswordResetIn"]) => unwrap(api.POST("/v1/auth/password/reset", { body })),
    meta: { silent: true },
  });
}

export function useChangePassword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["PasswordChangeIn"]) => unwrap(api.POST("/v1/auth/password/change", { body })),
    meta: { silent: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.me }),
  });
}

export function useDeleteAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["AccountDeleteIn"]) => unwrap(api.DELETE("/v1/auth/me", { body })),
    meta: { silent: true },
    onSuccess: () => qc.clear(),
  });
}

export function useDeleteWorkspace(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (confirm_name: string) =>
      unwrap(api.DELETE("/v1/orgs/{org_id}", { ...path(orgId), body: { confirm_name } })),
    meta: { silent: true },
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.me }),
  });
}

export function useTransferOwnership(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (user_id: string) =>
      unwrap(api.POST("/v1/orgs/{org_id}/transfer-ownership", { ...path(orgId), body: { user_id } })),
    meta: { silent: true },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.me });
      qc.invalidateQueries({ queryKey: keys.members(orgId) });
    },
  });
}

/** Download everything stored about the signed-in person as a JSON file. */
export async function downloadAccountExport() {
  const data = await unwrap(api.GET("/v1/auth/me/export"));
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "compeior-account-export.json";
  a.click();
  URL.revokeObjectURL(url);
}

// ------------------------------------------------------- notifications

export function useInbox(orgId: string) {
  return useQuery({
    queryKey: keys.inbox(orgId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/inbox", path(orgId))),
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
}

export function useMarkRead(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids?: string[]) =>
      unwrap(api.POST("/v1/orgs/{org_id}/inbox/read", { ...path(orgId), body: ids ? { ids } : {} })),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.inbox(orgId) }),
  });
}

export function useResendVerification() {
  return useMutation({ mutationFn: () => unwrap(api.POST("/v1/auth/verify-email/resend")) });
}

export function useCreateOrg() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/v1/orgs", { body: { name } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.me }),
  });
}

export function useUsage(orgId: string) {
  return useQuery({ queryKey: keys.usage(orgId), queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/usage", path(orgId))) });
}

export function useSubscription(orgId: string) {
  return useQuery({
    queryKey: keys.subscription(orgId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/subscription", path(orgId))),
  });
}

export function usePlans() {
  return useQuery({ queryKey: keys.plans, queryFn: () => unwrap(api.GET("/v1/plans")), staleTime: 3_600_000 });
}

export function useUsagePreview(orgId: string) {
  return useMutation({
    mutationFn: (body: Schemas["UsagePreviewIn"]) =>
      unwrap(api.POST("/v1/orgs/{org_id}/usage/preview", { ...path(orgId), body })),
  });
}

export function usePlanChangePreview(orgId: string) {
  return useMutation({
    mutationFn: (body: Schemas["PlanChangeIn"]) =>
      unwrap(api.POST("/v1/orgs/{org_id}/subscription/plan-change/preview", { ...path(orgId), body })),
  });
}

/** Payment pages are only ever opened on Stripe's own site (Checkout, Portal,
 * hosted invoice), so nothing can send a paying customer to a look-alike;
 * plain http is allowed for localhost during development. */
export function isSafeRedirect(url: string): boolean {
  try {
    const u = new URL(url);
    if (u.protocol === "http:") return u.hostname === "localhost";
    return u.protocol === "https:" && !u.username && !u.password && !u.port
      && (u.hostname === "stripe.com" || u.hostname.endsWith(".stripe.com"));
  } catch {
    return false;
  }
}

function openPaymentPage(url: string) {
  if (!isSafeRedirect(url)) {
    throw new ApiError(0, "unsafe_payment_page", "The payment page address wasn't Stripe's, so it wasn't opened.", null);
  }
  window.location.assign(url);
}

/** Follow a billing response to the provider's hosted page. Returns true
 * when the browser is leaving. */
export function followCheckout(result: unknown): boolean {
  const url = (result as { checkout_url?: string | null } | null)?.checkout_url;
  if (!url) return false;
  openPaymentPage(url);
  return true;
}

/** An Idempotency-Key per purchase. Until the server gives a definite answer
 * (success or a 4xx), trying the same purchase again sends the same key, so a
 * timeout followed by a second click can't charge twice. */
export class PurchaseKeys {
  private keys = new Map<string, string>();

  async run<T>(purchase: unknown, send: (key: string) => Promise<T>): Promise<T> {
    const id = JSON.stringify(purchase);
    const key = this.keys.get(id) ?? crypto.randomUUID();
    this.keys.set(id, key);
    try {
      const result = await send(key);
      this.keys.delete(id);
      return result;
    } catch (err) {
      const inDoubt = !(err instanceof ApiError) || err.status === 0 || err.status >= 500 || err.code === "idempotency_in_progress";
      if (!inDoubt) this.keys.delete(id);
      throw err;
    }
  }
}

function usePurchaseKeys(): PurchaseKeys {
  return React.useState(() => new PurchaseKeys())[0];
}

const withKey = (orgId: string, key: string) => ({ ...path(orgId), headers: { "Idempotency-Key": key } });

/** The purchase went through although its first answer was lost. */
function alreadyApplied(err: unknown): boolean {
  return err instanceof ApiError
    && ["change_already_submitted", "checkout_already_paid", "subscription_exists"].includes(err.code);
}

export function useBillingRefresh(orgId: string) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: keys.subscription(orgId) });
    qc.invalidateQueries({ queryKey: keys.usage(orgId) });
  };
}

/** Downgrades are scheduled (201). Upgrades return a CheckoutOut: applied
 * now, or a hosted page to finish payment, which this follows. */
export function useSchedulePlanChange(orgId: string) {
  const refresh = useBillingRefresh(orgId);
  const keysFor = usePurchaseKeys();
  return useMutation({
    mutationFn: (body: Schemas["PlanChangeIn"]) => keysFor.run(body, (key) =>
      unwrap(api.POST("/v1/orgs/{org_id}/subscription/plan-change", { ...withKey(orgId, key), body }))),
    onSuccess: (data) => { if (!followCheckout(data)) refresh(); },
    onError: (err) => { if (alreadyApplied(err)) refresh(); },
  });
}

export function useCheckout(orgId: string) {
  const refresh = useBillingRefresh(orgId);
  const keysFor = usePurchaseKeys();
  return useMutation({
    mutationFn: async (body: Schemas["CheckoutIn"]) => {
      const result = await keysFor.run(body, (key) =>
        unwrap(api.POST("/v1/orgs/{org_id}/billing/checkout", { ...withKey(orgId, key), body })));
      followCheckout(result); // inside the mutation, so a refused address shows as an error
      return result;
    },
    onError: (err) => { if (alreadyApplied(err)) refresh(); },
  });
}

/** Ask the server how the latest checkout ended. The server asks Stripe;
 * the address the browser came back on proves nothing. */
export function useConfirmCheckout(orgId: string) {
  return useMutation({
    mutationFn: () => unwrap(api.POST("/v1/orgs/{org_id}/billing/checkout/confirm", path(orgId))),
  });
}

export function useBuyAddon(orgId: string) {
  const refresh = useBillingRefresh(orgId);
  const keysFor = usePurchaseKeys();
  return useMutation({
    mutationFn: (body: Schemas["AddonPurchaseIn"]) => keysFor.run(body, (key) =>
      unwrap(api.POST("/v1/orgs/{org_id}/billing/addons", { ...withKey(orgId, key), body }))),
    onSuccess: (data) => { if (!followCheckout(data)) refresh(); },
    onError: (err) => { if (alreadyApplied(err)) refresh(); },
  });
}

export function useBillingPortal(orgId: string) {
  return useMutation({
    mutationFn: () => unwrap(api.POST("/v1/orgs/{org_id}/billing/portal", path(orgId))),
    onSuccess: (data) => openPaymentPage(data.url),
  });
}

export function useCancelPlanChange(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.DELETE("/v1/orgs/{org_id}/subscription/plan-change", path(orgId))),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.subscription(orgId) }),
  });
}

// --------------------------------------------------- competitors, watches

export function useCompetitors(orgId: string) {
  return useQuery({
    queryKey: keys.competitors(orgId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/competitors", { params: { path: { org_id: orgId }, query: { status: "active" } } })),
  });
}

function invalidateOrg(qc: ReturnType<typeof useQueryClient>, orgId: string) {
  return qc.invalidateQueries({ queryKey: ["org", orgId] });
}

/** `silent`: the caller shows errors itself, so no error toast. */
export function useCreateCompetitor(orgId: string, { silent = false } = {}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["CompetitorCreate"]) =>
      unwrap(api.POST("/v1/orgs/{org_id}/competitors", { ...path(orgId), body })),
    onSuccess: () => invalidateOrg(qc, orgId),
    meta: { silent },
  });
}

export function useArchiveCompetitor(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (competitorId: string) =>
      unwrap(api.DELETE("/v1/orgs/{org_id}/competitors/{competitor_id}", { params: { path: { org_id: orgId, competitor_id: competitorId } } })),
    onSuccess: () => invalidateOrg(qc, orgId),
  });
}

export function useUpdateCompetitor(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ competitorId, body }: { competitorId: string; body: Schemas["CompetitorUpdate"] }) =>
      unwrap(api.PATCH("/v1/orgs/{org_id}/competitors/{competitor_id}", { params: { path: { org_id: orgId, competitor_id: competitorId } }, body })),
    onSuccess: () => invalidateOrg(qc, orgId),
  });
}

/** Ask the server to suggest pages for a competitor's website. The server
 * fetches the site (never the browser); repeating while a job is queued
 * returns the same job. */
export function useStartDiscovery(orgId: string) {
  return useMutation({
    mutationFn: (competitorId: string) =>
      unwrap(api.POST("/v1/orgs/{org_id}/competitors/{competitor_id}/discover", {
        params: { path: { org_id: orgId, competitor_id: competitorId } },
      })),
    meta: { silent: true },
  });
}

/** Poll a discovery job every 1.5 s until it completes or fails. */
export function useDiscovery(orgId: string, competitorId: string | null, jobId: string | null) {
  return useQuery({
    queryKey: keys.discovery(orgId, competitorId ?? "", jobId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/competitors/{competitor_id}/discover", {
      params: { path: { org_id: orgId, competitor_id: competitorId! }, query: { job_id: jobId! } },
    })),
    enabled: !!competitorId && !!jobId,
    refetchInterval: (q) => (q.state.data?.status === "queued" ? 1500 : false),
    meta: { silent: true },
  });
}

export function useWatch(orgId: string, watchId: string) {
  return useQuery({
    queryKey: keys.watch(orgId, watchId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/watches/{watch_id}", { params: { path: { org_id: orgId, watch_id: watchId } } })),
  });
}

export function useWatches(orgId: string) {
  return useQuery({
    queryKey: keys.watches(orgId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/watches", path(orgId))),
  });
}

/** `silent`: the caller shows errors itself, so no error toast. */
export function useCreateWatch(orgId: string, { silent = false } = {}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["WatchCreate"]) =>
      unwrap(api.POST("/v1/orgs/{org_id}/watches", { ...path(orgId), body })),
    onSuccess: () => invalidateOrg(qc, orgId),
    meta: { silent },
  });
}

export function useUpdateWatch(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ watchId, body }: { watchId: string; body: Schemas["WatchUpdate"] }) =>
      unwrap(api.PATCH("/v1/orgs/{org_id}/watches/{watch_id}", { params: { path: { org_id: orgId, watch_id: watchId } }, body })),
    onSuccess: () => invalidateOrg(qc, orgId),
  });
}

export function useManualCheck(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (watchId: string) =>
      unwrap(api.POST("/v1/orgs/{org_id}/watches/{watch_id}/checks", {
        params: { path: { org_id: orgId, watch_id: watchId } },
        // One logical check per click: a network retry of the same click is replayed, not re-charged.
        headers: { "Idempotency-Key": crypto.randomUUID() },
      })),
    onSettled: () => invalidateOrg(qc, orgId),
  });
}

// --------------------------------------------------------------- events

export function useEvents(orgId: string, filters: EventFilters) {
  return useInfiniteQuery({
    queryKey: keys.events(orgId, filters),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      unwrap(api.GET("/v1/orgs/{org_id}/events", {
        params: { path: { org_id: orgId }, query: { ...filters, limit: 20, cursor: pageParam } },
      })),
    getNextPageParam: (last) => last.next_cursor,
  });
}

export function useEvent(orgId: string, eventId: string) {
  return useQuery({
    queryKey: keys.event(orgId, eventId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/events/{event_id}", { params: { path: { org_id: orgId, event_id: eventId } } })),
  });
}

export function useEventSummary(orgId: string, days = 7) {
  return useQuery({
    queryKey: keys.summary(orgId, days),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/events/summary", { params: { path: { org_id: orgId }, query: { days } } })),
  });
}

// ---------------------------------------------------------------- saved

export function useSaved(orgId: string) {
  return useQuery({ queryKey: keys.saved(orgId), queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/saved", path(orgId))) });
}

export function useSavedIds(orgId: string) {
  return useQuery({
    queryKey: keys.savedIds(orgId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/saved/ids", path(orgId))),
    select: (d) => new Set(d.ids),
  });
}

/** Save or unsave a feed item. The ID list updates optimistically. */
export function useToggleSaved(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ eventId, save }: { eventId: string; save: boolean }) => {
      const params = { params: { path: { org_id: orgId, event_id: eventId } } };
      return unwrap(save ? api.PUT("/v1/orgs/{org_id}/saved/{event_id}", params) : api.DELETE("/v1/orgs/{org_id}/saved/{event_id}", params));
    },
    onMutate: async ({ eventId, save }) => {
      await qc.cancelQueries({ queryKey: keys.savedIds(orgId) });
      const before = qc.getQueryData<Schemas["SavedIds"]>(keys.savedIds(orgId));
      if (before) {
        const ids = before.ids.filter((x) => x !== eventId);
        qc.setQueryData(keys.savedIds(orgId), { ids: save ? [eventId, ...ids] : ids });
      }
      return { before };
    },
    onError: (_e, _v, ctx) => { if (ctx?.before) qc.setQueryData(keys.savedIds(orgId), ctx.before); },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.saved(orgId) }),
  });
}

// ---------------------------------------------------------------- audit

export function useAudit(orgId: string, action: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: keys.audit(orgId, action),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      unwrap(api.GET("/v1/orgs/{org_id}/audit", {
        params: { path: { org_id: orgId }, query: { action: action || undefined, limit: 50, cursor: pageParam } },
      })),
    getNextPageParam: (last) => last.next_cursor,
    enabled,
  });
}

// -------------------------------------------------------------- analyze

/** Paste-and-analyze: plans and highlights for a link, a name or pasted
 * pricing text. Nothing is stored; errors are shown inline, not as toasts. */
export function useAnalyze(orgId: string) {
  return useMutation({
    mutationFn: (input: string) => unwrap(api.POST("/v1/orgs/{org_id}/analyze", { ...path(orgId), body: { input } })),
    meta: { silent: true },
  });
}

/** Whether this server has the optional assistant (a model key) configured. */
export function useAssistantStatus(orgId: string) {
  return useQuery({
    queryKey: keys.assistant(orgId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/assistant", path(orgId))),
    staleTime: Infinity,
  });
}

/** One assistant reply to the conversation so far (the browser keeps the history). */
export function useAsk(orgId: string) {
  return useMutation({
    mutationFn: (messages: Schemas["AssistantTurn"][]) =>
      unwrap(api.POST("/v1/orgs/{org_id}/assistant/messages", { ...path(orgId), body: { messages } })),
    meta: { silent: true },
  });
}

// --------------------------------------------------------------- public

export function useContact() {
  return useMutation({
    mutationFn: (body: Schemas["ContactIn"]) => unwrap(api.POST("/v1/contact", { body })),
    meta: { silent: true },
  });
}

// ----------------------------------------------------------------- team

export function useMembers(orgId: string) {
  return useQuery({ queryKey: keys.members(orgId), queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/members", path(orgId))) });
}

export function useInvites(orgId: string, enabled = true) {
  return useQuery({
    queryKey: keys.invites(orgId),
    queryFn: () => unwrap(api.GET("/v1/orgs/{org_id}/invites", path(orgId))),
    enabled,
  });
}

export function useInvite(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["InviteCreate"]) => unwrap(api.POST("/v1/orgs/{org_id}/invites", { ...path(orgId), body })),
    onSuccess: () => invalidateOrg(qc, orgId),
  });
}

export function useRevokeInvite(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (inviteId: string) =>
      unwrap(api.DELETE("/v1/orgs/{org_id}/invites/{invite_id}", { params: { path: { org_id: orgId, invite_id: inviteId } } })),
    onSuccess: () => invalidateOrg(qc, orgId),
  });
}

export function useRemoveMember(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(api.DELETE("/v1/orgs/{org_id}/members/{user_id}", { params: { path: { org_id: orgId, user_id: userId } } })),
    onSuccess: () => invalidateOrg(qc, orgId),
  });
}

export function useUpdateMember(orgId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, body }: { userId: string; body: Schemas["MemberUpdate"] }) =>
      unwrap(api.PATCH("/v1/orgs/{org_id}/members/{user_id}", { params: { path: { org_id: orgId, user_id: userId } }, body })),
    onSuccess: () => invalidateOrg(qc, orgId),
  });
}

// ---------------------------------------------------------------- admin

export function useAdminConsole(days: number, enabled: boolean) {
  return useQuery({
    queryKey: keys.console(days),
    queryFn: () => unwrap(api.GET("/v1/admin/console", { params: { query: { days } } })),
    enabled,
  });
}

export function usePauseSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ sourceId, reason }: { sourceId: string; reason: string }) =>
      unwrap(api.POST("/v1/admin/sources/{source_id}/pause", { params: { path: { source_id: sourceId } }, body: { reason } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin"] }),
  });
}

export function useResumeSource() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ sourceId, reason }: { sourceId: string; reason: string }) =>
      unwrap(api.POST("/v1/admin/sources/{source_id}/resume", { params: { path: { source_id: sourceId } }, body: { reason } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin"] }),
  });
}
