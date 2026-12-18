"use client";
import { Plus } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { EmptyBlock, QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { WATCH_STATES, type WatchState } from "@/components/status-badge";
import { QuotaBanner } from "@/components/usage/quota-banner";
import { WatchRow } from "@/components/watch/watch-row";
import { Button } from "@/components/ui/button";
import { Stat } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/input";
import { Table, TBody, Th, THead } from "@/components/ui/table";
import { fmtDate } from "@/lib/format";
import { useCompetitors, useUsage, useWatches } from "@/lib/queries";
import { can } from "@/lib/roles";

const ATTENTION: WatchState[] = ["failed", "blocked", "stale", "quota_exhausted"];

export default function WatchlistPage() {
  const { orgId, role, readOnly } = useOrgCtx();
  const watches = useWatches(orgId);
  const competitors = useCompetitors(orgId);
  const usage = useUsage(orgId);
  const [filter, setFilter] = React.useState<"" | WatchState>("");
  const [query, setQuery] = React.useState("");
  const names = new Map((competitors.data ?? []).map((c) => [c.id, c.name]));
  const u = usage.data;

  return (
    <>
      <PageHeader
        title="Watchlist"
        description={u ? `${(u.checks.remaining ?? 0).toLocaleString()} of ${(u.checks.limit ?? 0).toLocaleString()} checks left this cycle · resets ${fmtDate(u.next_reset)}` : "Review page health and upcoming checks."}
        actions={can(role, "manageWatches", readOnly) && (
          <Button asChild size="lg"><Link href={`/orgs/${orgId}/setup`}><Plus aria-hidden /> Add pages</Link></Button>
        )}
      />
      {u && <QuotaBanner usage={u} />}
      <QueryState query={watches} loadingLabel="Loading watchlist"
        isEmpty={(d) => d.filter((w) => w.status !== "archived").length === 0}
        empty={<EmptyBlock title="No pages monitored yet"><Link className="font-bold text-cobalt" href={`/orgs/${orgId}/setup`}>Find a competitor&apos;s pricing pages</Link> to start.</EmptyBlock>}>
        {(list) => {
          const current = list.filter((w) => w.status !== "archived");
          const q = query.trim().toLowerCase();
          const visible = current.filter((w) => (!filter || w.status === filter)
            && (!q || w.url.toLowerCase().includes(q) || (names.get(w.competitor_id) ?? "").toLowerCase().includes(q)));
          return (
            <>
              <div className="grid grid-cols-3 gap-1.5 tablet:gap-4">
                <Stat label="Monitored pages" value={current.length} />
                <Stat label="Active" value={current.filter((w) => w.status === "active").length} />
                <Stat label="Needs attention" value={current.filter((w) => ATTENTION.includes(w.status)).length} />
              </div>
              <div className="flex flex-wrap items-end justify-between gap-3">
                <Field label="Search pages" htmlFor="watch-search" className="w-full tablet:w-[320px]">
                  <Input id="watch-search" type="search" placeholder="Search by competitor or domain" value={query}
                    onChange={(e) => setQuery(e.target.value)} className="min-h-10 text-[0.92rem]" />
                </Field>
                <Field label="Filter by state" htmlFor="state-filter" className="w-full tablet:w-[200px]">
                  <Select id="state-filter" value={filter} onChange={(e) => setFilter(e.target.value as WatchState | "")}>
                    <option value="">All states</option>
                    {(Object.keys(WATCH_STATES) as WatchState[]).filter((s) => s !== "archived").map((s) => (
                      <option key={s} value={s}>{WATCH_STATES[s].label}</option>
                    ))}
                  </Select>
                </Field>
              </div>
              <Table caption="Monitored pages">
                <THead><tr><Th>Competitor / page</Th><Th>Status</Th><Th>Last success</Th><Th>Next check</Th><Th>Interval</Th><Th>Actions</Th></tr></THead>
                <TBody>
                  {visible.map((w) => <WatchRow key={w.id} w={w} competitor={names.get(w.competitor_id) ?? "—"} usage={u} />)}
                </TBody>
              </Table>
              {visible.length === 0 && <p className="text-steel">No pages match. Clear the search or choose another state.</p>}
            </>
          );
        }}
      </QueryState>
    </>
  );
}
