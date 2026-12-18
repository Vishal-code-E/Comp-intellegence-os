"use client";
import { SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { ChangeList } from "@/components/signals/parts";
import { SourceHealth } from "@/components/watch/source-health";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/input";
import { EVENT_LABEL, EVENT_TYPES, type EventType } from "@/lib/events";
import { type EventFilters, useCompetitors, useEvents, useSavedIds, useWatches } from "@/lib/queries";

/** Filters live in the URL so a view can be shared. Local state answers the
 * click at once; the URL follows through the History API (no server trip). */
function useFilters(): [URLSearchParams, EventFilters, (patch: Record<string, string | string[] | null>) => void] {
  const urlParams = useSearchParams();
  const [query, setQuery] = React.useState(() => urlParams.toString());
  React.useEffect(() => setQuery(urlParams.toString()), [urlParams]);
  const params = React.useMemo(() => new URLSearchParams(query), [query]);
  const filters: EventFilters = {
    type: params.getAll("type").filter((t): t is EventType => (EVENT_TYPES as string[]).includes(t)),
    competitor_id: params.get("competitor") || undefined,
    since: params.get("since") ? `${params.get("since")}T00:00:00Z` : undefined,
    until: params.get("until") ? `${params.get("until")}T23:59:59Z` : undefined,
    min_confidence: params.get("confidence") ? Number(params.get("confidence")) : undefined,
  };
  if (!filters.type?.length) delete filters.type;
  const set = (patch: Record<string, string | string[] | null>) => {
    const next = new URLSearchParams(query);
    for (const [k, v] of Object.entries(patch)) {
      next.delete(k);
      if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
      else if (v) next.set(k, v);
    }
    const text = next.toString();
    setQuery(text);
    window.history.replaceState(null, "", text ? `?${text}` : window.location.pathname);
  };
  return [params, filters, set];
}

function Feed() {
  const { orgId } = useOrgCtx();
  const [params, filters, setFilters] = useFilters();
  const events = useEvents(orgId, filters);
  const competitors = useCompetitors(orgId);
  const watches = useWatches(orgId);
  const saved = useSavedIds(orgId);
  const types = params.getAll("type");
  const items = events.data?.pages.flatMap((p) => p.items) ?? [];
  const extra = ["since", "until", "confidence"].filter((k) => params.has(k)).length + types.length;
  const filtered = extra > 0 || params.has("competitor");
  const [showMore, setShowMore] = React.useState(extra > 0);

  return (
    <>
      <PageHeader
        title="Change feed"
        description="Confirmed competitor changes, newest first. A change is confirmed after two consecutive checks."
        actions={
          <>
            <Field label="Competitor" htmlFor="f-competitor" className="w-[min(220px,100%)]">
              <Select id="f-competitor" value={params.get("competitor") ?? ""} onChange={(e) => setFilters({ competitor: e.target.value || null })}>
                <option value="">All companies</option>
                {(competitors.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </Select>
            </Field>
            <Button variant="outline" className="self-end" aria-expanded={showMore} aria-controls="feed-filters" onClick={() => setShowMore((v) => !v)}>
              <SlidersHorizontal aria-hidden /> Filters{extra > 0 && <span className="rounded-md bg-[#e9efff] px-1.5 text-[0.78rem] text-cobalt">{extra}</span>}
            </Button>
          </>
        }
      />
      {showMore && (
        <form id="feed-filters" aria-label="Filter events" onSubmit={(e) => e.preventDefault()}
          className="grid gap-5 rounded-2xl border border-line bg-white p-5 tablet:p-6">
          <fieldset className="grid gap-2.5">
            <legend className="mb-2 text-[0.91rem] font-bold">Event type</legend>
            <div className="flex flex-wrap gap-x-5 gap-y-2.5">
              {EVENT_TYPES.map((t) => (
                <label key={t} className="flex items-center gap-2 text-[0.93rem]">
                  <input type="checkbox" className="size-[18px] accent-[var(--blue)]" checked={types.includes(t)}
                    onChange={(e) => setFilters({ type: e.target.checked ? [...types, t] : types.filter((x) => x !== t) })} />
                  {EVENT_LABEL[t]}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="grid gap-4 phone:grid-cols-3">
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
            <Button type="button" variant="text" className="justify-self-start"
              onClick={() => setFilters({ type: [], competitor: null, since: null, until: null, confidence: null })}>
              Clear filters
            </Button>
          )}
        </form>
      )}

      <div className="grid gap-4 wide:grid-cols-[minmax(0,1fr)_300px]">
        <div className="grid min-w-0 content-start gap-4">
          {events.isPending ? <LoadingBlock label="Loading events" /> : events.isError ? (
            <ErrorBlock error={events.error} onRetry={() => events.refetch()} />
          ) : items.length === 0 ? (
            <EmptyBlock title={filtered ? "No events match these filters" : "No competitor changes yet"}>
              {filtered ? "Try widening the filters." : "Events appear after a change is seen on two consecutive checks."}
            </EmptyBlock>
          ) : (
            <div className="overflow-hidden rounded-2xl border border-line bg-white [&_ul>li:first-child>div]:border-t-0">
              <ChangeList events={items} orgId={orgId} savedIds={saved.data} withPrice label="Events" testId="event-list"
                hrefFor={(e) => `/orgs/${orgId}/feed/${e.id}`} />
            </div>
          )}
          {events.hasNextPage && (
            <Button variant="outline" className="justify-self-center" onClick={() => events.fetchNextPage()} disabled={events.isFetchingNextPage}>
              {events.isFetchingNextPage ? "Loading…" : "Load more"}
            </Button>
          )}
          <Alert tone="info" title="Only confirmed changes appear here">
            Unconfirmed differences and failed checks stay on the <Link href={`/orgs/${orgId}/watchlist`} className="font-bold text-current underline">watchlist</Link>.
            Product and changelog extraction aren&apos;t available yet.
          </Alert>
        </div>
        <aside aria-label="Source health">{watches.data && <SourceHealth orgId={orgId} watches={watches.data} />}</aside>
      </div>
    </>
  );
}

export default function FeedPage() {
  return <React.Suspense fallback={<LoadingBlock />}><Feed /></React.Suspense>;
}
