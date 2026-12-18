"use client";
import Link from "next/link";
import type { Schemas } from "@/lib/api/client";
import { hostOf } from "@/lib/events";
import { explainPolicy } from "@/lib/explain";
import { fmtRelative } from "@/lib/format";
import { StatusBadge } from "../status-badge";

const UNHEALTHY = new Set(["failed", "blocked", "stale"]);

/** Collection problems are health, not competitor intelligence. */
export function SourceHealth({ orgId, watches }: { orgId: string; watches: Schemas["WatchOut"][] }) {
  const bad = watches.filter((w) => UNHEALTHY.has(w.status));
  return (
    <section aria-labelledby="health-title" className="rounded-2xl border border-line bg-white p-5">
      <h2 id="health-title" className="text-[1.05rem] font-bold tracking-[-0.035em]">Source health</h2>
      <p className="mt-1 text-[0.88rem] text-steel">Fetch problems appear here, never as competitor events.</p>
      {bad.length === 0 ? (
        <p className="mt-4 text-[0.92rem]">All monitored pages are collecting normally.</p>
      ) : (
        <ul className="mt-3 grid gap-3" data-testid="health-list">
          {bad.map((w) => (
            <li key={w.id} className="grid gap-1 border-t border-line pt-3 text-[0.9rem]">
              <div className="flex flex-wrap items-center gap-2"><StatusBadge status={w.status} /><span className="break-all">{hostOf(w.url)}</span></div>
              <p className="text-[0.82rem] text-steel">
                {w.status === "blocked" ? explainPolicy(w.source_policy_status === "approved" ? "blocked" : w.source_policy_status, w.status_reason) : w.status_reason}
                {" · "}last success {fmtRelative(w.last_success_at)}
              </p>
            </li>
          ))}
        </ul>
      )}
      <Link href={`/orgs/${orgId}/watchlist`} className="mt-4 inline-block text-[0.9rem] font-bold text-cobalt">Open watchlist</Link>
    </section>
  );
}
