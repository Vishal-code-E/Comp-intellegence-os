/** Plain-language audit lines. Details come from the server allowlist only. */
export type AuditDetails = Record<string, string | number | boolean | null>;

export const AUDIT_FILTERS: { value: string; label: string }[] = [
  { value: "", label: "All activity" },
  { value: "member.", label: "Members" },
  { value: "invite.", label: "Invites" },
  { value: "competitor.", label: "Competitors" },
  { value: "watch.", label: "Pages" },
  { value: "discovery.", label: "Discovery" },
  { value: "billing.", label: "Billing" },
  { value: "subscription.", label: "Plan changes" },
  { value: "org.", label: "Workspace" },
];

const VERBS: Record<string, string> = {
  "org.created": "created the workspace",
  "org.renamed": "renamed the workspace",
  "org.ownership_transferred": "transferred ownership",
  "invite.created": "invited",
  "invite.revoked": "revoked the invite for",
  "invite.accepted": "accepted an invite",
  "member.updated": "updated member",
  "member.removed": "removed member",
  "competitor.created": "added competitor",
  "competitor.updated": "updated competitor",
  "competitor.archived": "archived competitor",
  "discovery.requested": "searched for pages",
  "watch.created": "started monitoring",
  "watch.updated": "changed a page",
  "watch.archived": "archived a page",
  "watch.check_requested": "requested a check",
  "watch.check_dispatch_failed": "requested a check that couldn't start",
  "billing.checkout_started": "started checkout",
  "billing.checkout_completed": "completed checkout",
  "billing.refunded": "received a refund",
  "billing.dispute_updated": "payment dispute",
  "billing.portal_opened": "opened the billing portal",
  "billing.addon_requested": "requested an add-on",
  "subscription.change_scheduled": "scheduled a plan change",
  "subscription.change_canceled": "canceled a scheduled plan change",
  "subscription.upgrade_requested": "requested an upgrade",
};

export function auditSentence(action: string, d: AuditDetails): string {
  const verb = VERBS[action] ?? action.replace(/[._]/g, " ");
  const obj = d.email ?? d.name ?? d.url ?? d.website ?? "";
  const extras: string[] = [];
  if (action === "org.renamed" && d.previous) return `renamed the workspace from “${d.previous}” to “${d.name}”`;
  if (d.role) extras.push(`as ${String(d.role)}`);
  if (d.status && action !== "member.removed") extras.push(`status ${String(d.status).replace(/_/g, " ")}`);
  if (d.plan) extras.push(`plan ${d.plan}`);
  if (d.to) extras.push(`to ${d.to}`);
  if (d.addon) extras.push(`${d.quantity ?? 1} × ${String(d.addon).replace(/_/g, " ")}`);
  return [verb, obj ? String(obj) : "", ...extras].filter(Boolean).join(" ");
}
