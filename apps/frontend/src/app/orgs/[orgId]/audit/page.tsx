"use client";
import * as React from "react";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Select } from "@/components/ui/input";
import { AUDIT_FILTERS, type AuditDetails, auditSentence } from "@/lib/audit";
import { fmtDateTime, fmtRelative } from "@/lib/format";
import { useAudit } from "@/lib/queries";
import { requiredRoles } from "@/lib/roles";

export default function AuditPage() {
  const { orgId, role } = useOrgCtx();
  // Owners and Admins can read the log, even while suspended (the API agrees).
  const allowed = role === "owner" || role === "admin";
  const [action, setAction] = React.useState("");
  const audit = useAudit(orgId, action, allowed);
  const items = audit.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageHeader title="Audit log" description="Who changed what in this workspace. Entries can't be edited or deleted."
        actions={allowed && (
          <Field label="Show" htmlFor="audit-filter" className="w-[min(220px,100%)]">
            <Select id="audit-filter" value={action} onChange={(e) => setAction(e.target.value)}>
              {AUDIT_FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </Select>
          </Field>
        )} />
      {!allowed ? (
        <Alert tone="neutral" title="Audit log is restricted">Viewing the audit log requires the {requiredRoles("manageTeam")} role.</Alert>
      ) : audit.isPending ? <LoadingBlock label="Loading activity" />
        : audit.isError ? <ErrorBlock error={audit.error} onRetry={() => audit.refetch()} />
        : items.length === 0 ? <EmptyBlock title="No activity yet">{action ? "Nothing of this kind has been recorded." : "Changes to this workspace are recorded here."}</EmptyBlock>
        : (
          <ol aria-label="Activity" className="overflow-hidden rounded-2xl border border-line bg-white" data-testid="audit-list">
            {items.map((e) => (
              <li key={e.id} className="grid gap-0.5 border-t border-[#edf0f5] px-5 py-3.5 first:border-0 tablet:grid-cols-[minmax(0,1fr)_auto] tablet:items-baseline tablet:gap-4">
                <p className="min-w-0 [overflow-wrap:anywhere]">
                  <b>{e.actor_name || e.actor_email || "System"}</b> {auditSentence(e.action, e.details as AuditDetails)}
                </p>
                <time dateTime={e.created_at} title={fmtDateTime(e.created_at)} className="text-[0.84rem] text-steel">{fmtRelative(e.created_at)}</time>
              </li>
            ))}
          </ol>
        )}
      {audit.hasNextPage && (
        <Button variant="outline" className="justify-self-center" onClick={() => audit.fetchNextPage()} disabled={audit.isFetchingNextPage}>
          {audit.isFetchingNextPage ? "Loading…" : "Load older activity"}
        </Button>
      )}
    </>
  );
}
