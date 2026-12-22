"use client";
import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ErrorBlock, LoadingBlock, QueryState } from "@/components/query-state";
import { RenderNote } from "@/components/render-note";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { ChangeList, PanelHead } from "@/components/signals/parts";
import { StatusBadge } from "@/components/status-badge";
import { nextCheck, StateReason, WatchActions } from "@/components/watch/watch-row";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PAGE_TYPE_LABEL } from "@/lib/discovery";
import { hostOf } from "@/lib/events";
import { fmtDateTime, fmtInterval, fmtRelative } from "@/lib/format";
import { useCompetitors, useEvents, useSavedIds, useUsage, useWatch } from "@/lib/queries";

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 border-b border-line py-3.5 last:border-0">
      <dt className="text-steel">{label}</dt>
      <dd className="min-w-0 text-right font-bold [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

export default function PageHistory() {
  const { orgId } = useOrgCtx();
  const { watchId } = useParams<{ watchId: string }>();
  const watch = useWatch(orgId, watchId);
  const competitors = useCompetitors(orgId);
  const usage = useUsage(orgId);
  const events = useEvents(orgId, { watch_id: watchId });
  const saved = useSavedIds(orgId);
  const items = events.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <Link href={`/orgs/${orgId}/watchlist`} className="inline-flex items-center gap-1.5 justify-self-start font-bold text-cobalt">
        <ArrowLeft aria-hidden className="size-4" /> Watchlist
      </Link>
      <QueryState query={watch} loadingLabel="Loading page">
        {(w) => {
          const name = competitors.data?.find((c) => c.id === w.competitor_id)?.name ?? "Competitor";
          return (
            <>
              <PageHeader title={name}
                description={<a href={w.url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 break-all font-normal text-steel hover:text-cobalt">
                  {hostOf(w.url)} <ExternalLink aria-hidden className="size-3.5" />
                </a>}
                actions={<StatusBadge status={w.status} reason={w.status_reason} />} />
              <div className="grid gap-4 tablet:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
                <Card className="p-5 tablet:p-6">
                  <h2 className="text-[1.12rem] font-bold tracking-[-0.045em]">Collection</h2>
                  <dl className="mt-2">
                    <Fact label="Page type">{PAGE_TYPE_LABEL[w.page_type]}</Fact>
                    <Fact label="Interval">{fmtInterval(w.interval_seconds)}</Fact>
                    <Fact label="Last success"><span title={fmtDateTime(w.last_success_at)}>{w.last_success_at ? fmtRelative(w.last_success_at) : "No successful check yet"}</span></Fact>
                    <Fact label="Last attempt">{w.last_checked_at ? fmtRelative(w.last_checked_at) : "Not checked yet"}</Fact>
                    <Fact label="Next check">{nextCheck(w, usage.data)}</Fact>
                    <Fact label="Watching since">{fmtDateTime(w.created_at)}</Fact>
                  </dl>
                  <StateReason w={w} />
                  <RenderNote status={w.render_status} />
                  <div className="mt-4"><WatchActions w={w} usage={usage.data} compact /></div>
                </Card>
                <section aria-labelledby="history-title" className="min-w-0 rounded-2xl border border-line bg-card">
                  <PanelHead id="history-title" title="Confirmed changes on this page" />
                  {events.isPending ? <div className="p-4"><LoadingBlock label="Loading changes" rows={3} /></div>
                    : events.isError ? <div className="p-4"><ErrorBlock error={events.error} onRetry={() => events.refetch()} /></div>
                    : (
                      <ChangeList events={items} orgId={orgId} savedIds={saved.data} hrefFor={(e) => `/orgs/${orgId}/feed/${e.id}`}
                        empty={w.status === "baseline_pending"
                          ? "Waiting for the first observation. A baseline is recorded before any change can be reported."
                          : "No confirmed changes yet. A change appears after it is seen on two consecutive checks."} />
                    )}
                  {events.hasNextPage && (
                    <div className="border-t border-line p-3 text-center">
                      <Button variant="outline" size="sm" onClick={() => events.fetchNextPage()} disabled={events.isFetchingNextPage}>
                        {events.isFetchingNextPage ? "Loading…" : "Load more"}
                      </Button>
                    </div>
                  )}
                </section>
              </div>
            </>
          );
        }}
      </QueryState>
    </>
  );
}
