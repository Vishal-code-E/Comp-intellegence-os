"use client";
import { Activity, Eye, Plus, Tag } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { ErrorBlock, LoadingBlock } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Breakdown, ChangeList, MetricCard, PanelHead } from "@/components/signals/parts";
import { QuotaBanner } from "@/components/usage/quota-banner";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { EVENT_STYLE, type EventType } from "@/lib/events";
import { useEventSummary, useEvents, useSavedIds, useUsage, useWatches } from "@/lib/queries";
import { can } from "@/lib/roles";

const PERIODS = [
  { days: 7, label: "Last 7 days" },
  { days: 30, label: "Last 30 days" },
  { days: 90, label: "Last 90 days" },
] as const;

const PRICE_TYPES: EventType[] = ["price_increase", "price_decrease"];

export default function OverviewPage() {
  const { orgId, orgName, role, readOnly } = useOrgCtx();
  const [days, setDays] = React.useState<number>(7);
  const summary = useEventSummary(orgId, days);
  const usage = useUsage(orgId);
  const watches = useWatches(orgId);
  const since = summary.data?.since;
  const recent = useEvents(orgId, since ? { since } : {});
  const saved = useSavedIds(orgId);
  const base = `/orgs/${orgId}`;

  const s = summary.data;
  const counts = Object.fromEntries((s?.by_type ?? []).map((t) => [t.event_type, t.count]));
  const pricing = PRICE_TYPES.reduce((n, t) => n + (counts[t] ?? 0), 0);
  const trend = s?.daily.map((d) => d.count) ?? [];
  const pages = watches.data?.filter((w) => w.status !== "archived") ?? [];
  const pending = pages.filter((w) => w.status === "baseline_pending").length;
  const unhealthy = pages.filter((w) => ["failed", "blocked", "stale"].includes(w.status)).length;
  const events = recent.data?.pages.flatMap((p) => p.items).slice(0, 5) ?? [];
  const periodText = days === 7 ? "in 7 days" : `in ${days} days`;
  const delta = s ? s.total - s.previous_total : 0;

  return (
    <>
      <PageHeader
        title="Overview"
        description={`What changed across ${orgName}'s competitors.`}
        actions={
          <>
            <label htmlFor="overview-period" className="sr-only">Period</label>
            <Select id="overview-period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="w-[11.5rem]">
              {PERIODS.map((p) => <option key={p.days} value={p.days}>{p.label}</option>)}
            </Select>
            {can(role, "manageWatches", readOnly) && (
              <Button asChild size="lg"><Link href={`${base}/setup`}><Plus aria-hidden /> Add competitor</Link></Button>
            )}
          </>
        }
      />
      {usage.data && <QuotaBanner usage={usage.data} />}
      {pages.length === 0 && watches.isSuccess && (
        <Alert tone="info" title="Start by finding pages to monitor">
          Add a competitor&apos;s website and choose its pricing pages. Changes appear here after they are seen on two consecutive checks.{" "}
          <Link href={`${base}/setup`} className="font-bold text-current underline">Find pages</Link>
        </Alert>
      )}
      {pending > 0 && (
        <Alert tone="neutral" title={`${pending} page${pending === 1 ? " is" : "s are"} waiting for a first observation`}>
          A baseline is recorded on the first successful check. No change can be reported before then.
        </Alert>
      )}
      {summary.isError ? <ErrorBlock error={summary.error} onRetry={() => summary.refetch()} /> : !s ? <LoadingBlock label="Loading overview" /> : (
        <>
          <div className="grid grid-cols-3 gap-1.5 tablet:gap-3.5">
            <MetricCard icon={Eye} label="Competitors" value={usage.data?.competitors.used ?? "—"}
              caption={`${pages.length} page${pages.length === 1 ? "" : "s"} monitored${unhealthy ? ` · ${unhealthy} need attention` : ""}`}
              color={EVENT_STYLE.price_increase.color} />
            <MetricCard icon={Activity} label="Changes detected" value={s.total}
              caption={delta === 0 ? `Same as the previous ${days} days` : `${delta > 0 ? "+" : ""}${delta} vs previous ${days} days`}
              trend={trend} color={EVENT_STYLE.plan_added.color} />
            <MetricCard icon={Tag} label="Price changes" value={pricing} caption={`Of ${s.total} confirmed ${periodText}`}
              color={EVENT_STYLE.price_decrease.color} />
          </div>
          <div className="grid grid-cols-1 gap-3 tablet:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)] tablet:gap-4 wide:grid-cols-[minmax(0,1.95fr)_minmax(0,1fr)]">
            <section aria-labelledby="recent-title" className="min-w-0 rounded-[14px] border border-line bg-white">
              <PanelHead id="recent-title" title="Recent changes">
                <Link href={`${base}/feed`} className="text-[0.88rem] font-bold text-cobalt">View all</Link>
              </PanelHead>
              {recent.isPending ? <div className="p-4"><LoadingBlock label="Loading changes" rows={3} /></div> : (
                <ChangeList events={events} orgId={orgId} savedIds={saved.data}
                  hrefFor={(e) => `${base}/feed/${e.id}`}
                  empty={`No confirmed changes ${periodText}.`} />
              )}
            </section>
            <Breakdown counts={counts} feedHref={(t) => `${base}/feed?type=${t}`} />
          </div>
          {s.by_competitor.length > 0 && (
            <section aria-labelledby="by-competitor" className="rounded-[14px] border border-line bg-white">
              <PanelHead id="by-competitor" title="Most active competitors" />
              <ul className="m-0 list-none p-0">
                {s.by_competitor.slice(0, 5).map((c) => (
                  <li key={c.competitor_id} className="flex items-center justify-between gap-3 border-t border-[#edf0f5] px-4 py-3 tablet:px-[18px]">
                    <Link href={`${base}/feed?competitor=${c.competitor_id}`} className="min-w-0 truncate font-bold text-ink">{c.competitor_name}</Link>
                    <span className="text-[0.9rem] text-steel">{c.count} change{c.count === 1 ? "" : "s"}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </>
  );
}
