"use client";
import Link from "next/link";
import { QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { QuotaBanner } from "@/components/usage/quota-banner";
import { UsagePreview } from "@/components/usage/usage-preview";
import { Badge } from "@/components/ui/badge";
import { Meter, MeterRow } from "@/components/ui/meter";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { useSubscription, useUsage } from "@/lib/queries";

function Panel({ id, title, description, children }: { id: string; title: string; description?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="grid gap-4 rounded-2xl border border-line bg-white p-5 tablet:p-6">
      <div>
        <h2 id={id} className="text-[1.25rem] font-bold tracking-[-0.045em]">{title}</h2>
        {description && <p className="mt-1 text-[0.92rem] text-steel">{description}</p>}
      </div>
      {children}
    </section>
  );
}

export default function UsagePage() {
  const { orgId } = useOrgCtx();
  const usage = useUsage(orgId);
  const sub = useSubscription(orgId);

  return (
    <>
      <PageHeader title="Usage" description="Logical checks, seats and pages this cycle. Teammates share one allowance."
        actions={<Link href={`/orgs/${orgId}/billing`} className="font-bold text-cobalt">Plan & billing</Link>} />
      <QueryState query={usage} loadingLabel="Loading usage">
        {(u) => (
          <>
            <QuotaBanner usage={u} />
            <Panel id="checks-title" title="Logical checks this cycle"
              description={<>{fmtDate(u.cycle.start)} – {fmtDate(u.cycle.end)} ({Math.round(u.cycle.days)} days) · resets {fmtDateTime(u.next_reset)}</>}>
              <Meter label="Logical checks used" used={u.checks.used} limit={u.checks.limit} className="h-3" />
              <dl className="grid grid-cols-2 gap-4 tablet:grid-cols-4">
                {[
                  ["Used", u.checks.committed, undefined],
                  ["Reserved (in progress)", u.checks.reserved, undefined],
                  ["Remaining", u.checks.remaining ?? 0, "checks-remaining"],
                  ["Allowance", u.checks.limit ?? 0, undefined],
                ].map(([label, value, testId]) => (
                  <div key={label as string}>
                    <dt className="text-[0.86rem] text-steel">{label}</dt>
                    <dd className="text-[1.6rem] font-bold tracking-[-0.05em] tabular-nums" data-testid={testId as string | undefined}>{(value as number).toLocaleString()}</dd>
                  </div>
                ))}
              </dl>
              <p>
                Current schedules use about <strong>{u.checks.projected_cycle_checks.toLocaleString()}</strong> checks per cycle.{" "}
                {u.checks.projected_exhaustion_at
                  ? <>At this rate checks run out on <strong>{fmtDateTime(u.checks.projected_exhaustion_at)}</strong>, before the reset.</>
                  : "At this rate they last until the reset."}
              </p>
              <div className="flex flex-wrap items-center gap-2 text-[0.9rem]">
                <span className="text-steel">Alerts sent this cycle:</span>
                {[70, 90, 100].map((t) => (
                  <Badge key={t} tone={u.checks.alerts_sent.includes(t) ? (t === 100 ? "danger" : "warning") : "muted"}>
                    {t}%{u.checks.alerts_sent.includes(t) ? " sent" : ""}
                  </Badge>
                ))}
              </div>
            </Panel>
            <Panel id="limits-title" title="Plan limits">
              <div className="grid gap-5 tablet:grid-cols-2">
                <MeterRow label="Seats" used={u.seats.used} limit={u.seats.limit ?? null} note={`${u.seats.members} members + ${u.seats.pending_invites} pending invites`} />
                <MeterRow label="Active pages" used={u.active_pages.used} limit={u.active_pages.limit ?? null} />
                <MeterRow label="Competitors" used={u.competitors.used} limit={u.competitors.limit ?? null} />
                <MeterRow label="Browser seconds" used={u.browser_seconds.used} limit={u.browser_seconds.limit ?? null} note="Used only for pages that need a browser to show prices." />
              </div>
            </Panel>
            <Panel id="preview-title" title="What if you add pages?" description="Projected from the real cycle lengths. Nothing is created.">
              <UsagePreview orgId={orgId} minInterval={sub.data?.effective_limits.min_interval_seconds} />
            </Panel>
          </>
        )}
      </QueryState>
    </>
  );
}
