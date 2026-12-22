"use client";
import { Printer } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { ErrorBlock, LoadingBlock } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Breakdown, CompanyTile, PriceDelta, TypeTag } from "@/components/signals/parts";
import { Button } from "@/components/ui/button";
import { Stat } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { buildBrief } from "@/lib/brief";
import { confidenceLabel, eventTitle, hostOf } from "@/lib/events";
import { fmtDate } from "@/lib/format";
import { useEventSummary, useEvents } from "@/lib/queries";

export default function BriefPage() {
  const { orgId, orgName } = useOrgCtx();
  const [days, setDays] = React.useState(7);
  const summary = useEventSummary(orgId, days);
  const s = summary.data;
  const events = useEvents(orgId, s ? { since: s.since, until: s.until } : {});
  // Pull every page of the window so the brief is complete.
  React.useEffect(() => {
    if (s && events.hasNextPage && !events.isFetchingNextPage) events.fetchNextPage();
  }, [s, events]);
  const items = events.data?.pages.flatMap((p) => p.items) ?? [];
  const complete = !!s && events.isSuccess && !events.hasNextPage;
  const brief = s && complete ? buildBrief(s, items) : null;
  // The summary counts whole UTC days; show those days, not local-time shifts.
  const utcDay = (iso: string) => new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }).format(new Date(iso));
  const range = s ? `${utcDay(s.since)} – ${utcDay(new Date(new Date(s.until).getTime() - 1).toISOString())}` : "";

  return (
    <>
      <PageHeader
        title="Weekly brief"
        description={s ? `${orgName} · ${range}` : "A dated summary of confirmed changes."}
        actions={
          <div className="sm-no-print flex flex-wrap items-center gap-3">
            <label htmlFor="brief-period" className="sr-only">Period</label>
            <Select id="brief-period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="w-[10.5rem]">
              <option value={7}>Last 7 days</option>
              <option value={14}>Last 14 days</option>
              <option value={30}>Last 30 days</option>
            </Select>
            <Button variant="outline" size="lg" onClick={() => window.print()} disabled={!brief}>
              <Printer aria-hidden /> Print or save PDF
            </Button>
          </div>
        }
      />
      {summary.isError ? <ErrorBlock error={summary.error} onRetry={() => summary.refetch()} />
        : events.isError ? <ErrorBlock error={events.error} onRetry={() => events.refetch()} />
        : !brief ? <LoadingBlock label="Preparing the brief" />
        : (
          <article aria-label="Brief" className="grid gap-[22px]">
            <section className="sm-print-avoid rounded-2xl border border-line bg-card p-5 tablet:p-7">
              <p className="text-[0.78rem] font-bold tracking-[0.11em] text-cobalt">SUMMARY</p>
              <p className="mt-3 text-[1.25rem] leading-[1.45] tracking-[-0.025em] tablet:text-[1.45rem]" data-testid="brief-headline">
                {brief.headline}
              </p>
              {brief.highlights.length > 0 && (
                <ul className="mt-4 grid list-disc gap-1.5 pl-5 text-[0.98rem]">
                  {brief.highlights.map((h) => <li key={h}>{h}</li>)}
                </ul>
              )}
            </section>
            <div className="grid grid-cols-3 gap-1.5 tablet:gap-4">
              <Stat label="Confirmed changes" value={s!.total} note={`${s!.previous_total} in the previous ${days} days`} />
              <Stat label="Competitors with changes" value={s!.by_competitor.length} />
              <Stat label="Price changes" value={brief.priceChanges} />
            </div>
            <div className="grid gap-4 tablet:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
              <section aria-labelledby="by-company" className="min-w-0 rounded-2xl border border-line bg-card p-5 tablet:p-6">
                <h2 id="by-company" className="text-[1.25rem] font-bold tracking-[-0.045em]">Changes by competitor</h2>
                {brief.groups.length === 0 ? (
                  <p className="mt-3 text-steel">No confirmed changes in this period. Monitoring continues on schedule.</p>
                ) : brief.groups.map((g) => (
                  <section key={g.competitorId} className="sm-print-avoid mt-5 border-t border-line pt-5 first-of-type:border-0 first-of-type:pt-0">
                    <h3 className="flex items-center gap-2.5 text-[1.05rem] font-bold">
                      <CompanyTile name={g.name} className="size-[28px] text-[0.95rem]" />{g.name}
                      <span className="text-[0.88rem] font-normal text-steel">{g.events.length} change{g.events.length === 1 ? "" : "s"}</span>
                    </h3>
                    <ul className="mt-3 grid gap-3">
                      {g.events.map((e) => (
                        <li key={e.id} className="grid gap-1">
                          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                            <TypeTag type={e.event_type} />
                            <Link href={`/orgs/${orgId}/feed/${e.id}`} className="font-bold text-ink hover:text-cobalt">{eventTitle(e)}</Link>
                            <PriceDelta event={e} />
                          </div>
                          <p className="text-[0.84rem] text-steel">
                            {fmtDate(e.confirmed_at)} · {hostOf(e.source_url)} · {confidenceLabel(e.confidence)}
                          </p>
                        </li>
                      ))}
                    </ul>
                  </section>
                ))}
              </section>
              <div className="sm-print-avoid"><Breakdown counts={brief.counts} title="By type" /></div>
            </div>
            <p className="text-[0.84rem] text-steel">
              Generated {fmtDate(new Date().toISOString())} from confirmed events only. Each change links to its evidence.{" "}
              <Link href={`/orgs/${orgId}/settings`} className="sm-no-print font-bold text-cobalt">Weekly brief by email</Link>
            </p>
          </article>
        )}
    </>
  );
}
