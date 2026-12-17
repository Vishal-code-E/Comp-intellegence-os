"use client";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { EVENT_LABEL, EVENT_TONE, type EventType, confidenceLabel, planName } from "@/components/feed/labels";
import { SourceHealth } from "@/components/feed/source-health";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/input";
import { fmtDateTime, fmtPriceValue } from "@/lib/format";
import { type EventFilters, useCompetitors, useEvents, useWatches } from "@/lib/queries";

const TYPES = Object.keys(EVENT_LABEL) as EventType[];

function useFilters(): [EventFilters, (patch: Record<string, string | string[] | null>) => void] {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const filters: EventFilters = {
    type: params.getAll("type").filter((t): t is EventType => (TYPES as string[]).includes(t)),
    competitor_id: params.get("competitor") || undefined,
    since: params.get("since") ? `${params.get("since")}T00:00:00Z` : undefined,
    until: params.get("until") ? `${params.get("until")}T23:59:59Z` : undefined,
    min_confidence: params.get("confidence") ? Number(params.get("confidence")) : undefined,
  };
  if (!filters.type?.length) delete filters.type;
  const set = (patch: Record<string, string | string[] | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      next.delete(k);
      if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
      else if (v) next.set(k, v);
    }
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };
  return [filters, set];
}

function Feed() {
  const { orgId } = useOrgCtx();
  const params = useSearchParams();
  const [filters, setFilters] = useFilters();
  const events = useEvents(orgId, filters);
  const competitors = useCompetitors(orgId);
  const watches = useWatches(orgId);
  const types = params.getAll("type");
  const items = events.data?.pages.flatMap((p) => p.items) ?? [];
  const filtered = types.length > 0 || params.has("competitor") || params.has("since") || params.has("until") || params.has("confidence");

  return (
    <>
      <PageHeader title="Intelligence feed" description="Confirmed competitor changes, newest first. A change is confirmed after two consecutive checks." />
      <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
        <div className="grid content-start gap-4">
          <Card className="p-4">
            <form className="grid gap-4" aria-label="Filter events" onSubmit={(e) => e.preventDefault()}>
              <fieldset className="grid gap-2">
                <legend className="mb-1 text-sm font-medium">Event type</legend>
                <div className="flex flex-wrap gap-x-4 gap-y-2">
                  {TYPES.map((t) => (
                    <label key={t} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={types.includes(t)}
                        onChange={(e) => setFilters({ type: e.target.checked ? [...types, t] : types.filter((x) => x !== t) })} />
                      {EVENT_LABEL[t]}
                    </label>
                  ))}
                </div>
              </fieldset>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <Field label="Competitor" htmlFor="f-competitor">
                  <Select id="f-competitor" value={params.get("competitor") ?? ""} onChange={(e) => setFilters({ competitor: e.target.value || null })}>
                    <option value="">All competitors</option>
                    {(competitors.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </Select>
                </Field>
                <Field label="From" htmlFor="f-since">
                  <Input id="f-since" type="date" value={params.get("since") ?? ""} onChange={(e) => setFilters({ since: e.target.value || null })} />
                </Field>
                <Field label="To" htmlFor="f-until">
                  <Input id="f-until" type="date" value={params.get("until") ?? ""} onChange={(e) => setFilters({ until: e.target.value || null })} />
                </Field>
                <Field label="Minimum confidence" htmlFor="f-confidence">
                  <Select id="f-confidence" value={params.get("confidence") ?? ""} onChange={(e) => setFilters({ confidence: e.target.value || null })}>
                    <option value="">Any</option>
                    <option value="0.7">70% or more</option>
                    <option value="0.9">90% or more</option>
                  </Select>
                </Field>
              </div>
              {filtered && (
                <Button type="button" variant="ghost" size="sm" className="justify-self-start"
                  onClick={() => setFilters({ type: [], competitor: null, since: null, until: null, confidence: null })}>
                  Clear filters
                </Button>
              )}
            </form>
          </Card>

          {events.isPending ? <LoadingBlock label="Loading events" /> : events.isError ? (
            <ErrorBlock error={events.error} onRetry={() => events.refetch()} />
          ) : items.length === 0 ? (
            <EmptyBlock title={filtered ? "No events match these filters" : "No competitor changes yet"}>
              {filtered ? "Try widening the filters." : "Events appear after a change is seen on two consecutive checks."}
            </EmptyBlock>
          ) : (
            <ol className="grid gap-3" aria-label="Events" data-testid="event-list">
              {items.map((ev) => (
                <li key={ev.id}>
                  <Card className="grid gap-2 p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={EVENT_TONE[ev.event_type]}>{EVENT_LABEL[ev.event_type]}</Badge>
                      <span className="font-medium">{ev.competitor_name}</span>
                      <span className="text-sm text-muted-foreground">· {planName(ev.field_key)}</span>
                    </div>
                    <p className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="text-muted-foreground line-through decoration-1">{fmtPriceValue(ev.old_value)}</span>
                      <ArrowRight className="size-4" aria-label="changed to" />
                      <span className="font-medium">{fmtPriceValue(ev.new_value)}</span>
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Observed {fmtDateTime(ev.confirmed_at)} · {confidenceLabel(ev.confidence)} · <span className="break-all">{ev.source_url}</span>
                    </p>
                    <Link href={`/orgs/${orgId}/feed/${ev.id}`} className="justify-self-start text-sm text-primary underline-offset-4 hover:underline">
                      Evidence and comparison<span className="sr-only"> for {ev.competitor_name} {EVENT_LABEL[ev.event_type]}</span>
                    </Link>
                  </Card>
                </li>
              ))}
            </ol>
          )}
          {events.hasNextPage && (
            <Button variant="outline" className="justify-self-center" onClick={() => events.fetchNextPage()} disabled={events.isFetchingNextPage}>
              {events.isFetchingNextPage ? "Loading…" : "Load more"}
            </Button>
          )}
        </div>
        <aside aria-label="Source health">{watches.data && <SourceHealth orgId={orgId} watches={watches.data} />}</aside>
      </div>
    </>
  );
}

export default function FeedPage() {
  return <React.Suspense fallback={<LoadingBlock />}><Feed /></React.Suspense>;
}
