"use client";
import { ArrowRight, Eye, ScanSearch } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { StatusBadge } from "@/components/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import type { Schemas } from "@/lib/api/client";
import { fmtRelative } from "@/lib/format";
import { useCompetitors, useWatches } from "@/lib/queries";

type Watch = Schemas["WatchOut"];

/** Most recently checked first; never-checked pages last, newest added first. */
export function recentWatches(watches: Watch[], n = 3): Watch[] {
  const at = (w: Watch) => Date.parse(w.last_checked_at ?? "") || 0;
  return [...watches]
    .sort((a, b) => at(b) - at(a) || Date.parse(b.created_at) - Date.parse(a.created_at))
    .slice(0, n);
}

function pagePath(url: string) {
  try {
    const u = new URL(url);
    return `${u.hostname.replace(/^www\./, "")}${u.pathname === "/" ? "" : u.pathname}`;
  } catch {
    return url;
  }
}

/** "Your recent checks": like a recents row, each card opens the page's history. */
export function RecentChecks({ orgId }: { orgId: string }) {
  const watches = useWatches(orgId);
  const competitors = useCompetitors(orgId);
  const names = React.useMemo(
    () => new Map((competitors.data ?? []).map((c) => [c.id, c.name])), [competitors.data]);

  if (watches.isError) return null; // the watchlist page explains errors; stay quiet here
  const list = watches.data ? recentWatches(watches.data) : [];

  return (
    <section aria-labelledby="recent-checks" className="grid gap-3">
      <div className="flex items-center justify-between gap-3">
        <h2 id="recent-checks" className="text-[0.95rem] font-bold text-steel">Your recent checks</h2>
        {list.length > 0 && (
          <Link href={`/orgs/${orgId}/watchlist`} className="inline-flex items-center gap-1 text-[0.9rem] font-bold text-cobalt">
            View all <ArrowRight aria-hidden className="size-3.5" />
          </Link>
        )}
      </div>
      {watches.isPending ? (
        <ul className="grid gap-3 tablet:grid-cols-3" aria-label="Loading recent checks">
          {[0, 1, 2].map((i) => <li key={i}><Skeleton className="h-[112px] rounded-2xl" /></li>)}
        </ul>
      ) : list.length === 0 ? (
        <Link href={`/orgs/${orgId}/setup`}
          className="flex items-center gap-3 rounded-2xl border border-dashed border-line bg-card p-4 text-[0.92rem] text-steel hover:border-cobalt hover:no-underline">
          <ScanSearch aria-hidden className="size-5 text-cobalt" />
          <span>No pages watched yet. <b className="text-cobalt">Find pages to watch</b></span>
        </Link>
      ) : (
        <ul className="grid gap-3 tablet:grid-cols-3">
          {list.map((w) => (
            <li key={w.id}>
              <Link href={`/orgs/${orgId}/watchlist/${w.id}`}
                className="group grid h-full content-between gap-3 rounded-2xl border border-line bg-card p-4 transition-colors hover:border-cobalt hover:no-underline">
                <span className="grid min-w-0 gap-0.5">
                  <b className="truncate text-foreground">{names.get(w.competitor_id) ?? pagePath(w.url).split("/")[0]}</b>
                  <span className="truncate text-[0.86rem] text-steel">{pagePath(w.url)}</span>
                </span>
                <span className="flex items-center justify-between gap-2 text-[0.82rem] text-steel">
                  <StatusBadge status={w.status} reason={w.status_reason} />
                  <span className="flex items-center gap-1">
                    <Eye aria-hidden className="size-3.5" />
                    {w.last_checked_at ? `Checked ${fmtRelative(w.last_checked_at)}` : "Not checked yet"}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
