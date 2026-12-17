"use client";
import Link from "next/link";
import type { Schemas } from "@/lib/api/client";
import { explainPolicy } from "@/lib/explain";
import { fmtRelative } from "@/lib/format";
import { StatusBadge } from "../status-badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../ui/card";

const UNHEALTHY = new Set(["failed", "blocked", "stale"]);

/** Collection problems are health, not competitor intelligence. */
export function SourceHealth({ orgId, watches }: { orgId: string; watches: Schemas["WatchOut"][] }) {
  const bad = watches.filter((w) => UNHEALTHY.has(w.status));
  return (
    <Card aria-labelledby="health-title">
      <CardHeader>
        <CardTitle id="health-title" as="h2">Source health</CardTitle>
        <CardDescription>Fetch problems appear here, never as competitor events.</CardDescription>
      </CardHeader>
      <CardContent>
        {bad.length === 0 ? (
          <p className="text-sm text-muted-foreground">All monitored pages are collecting normally.</p>
        ) : (
          <ul className="grid gap-3" data-testid="health-list">
            {bad.map((w) => (
              <li key={w.id} className="grid gap-1 text-sm">
                <div className="flex flex-wrap items-center gap-2"><StatusBadge status={w.status} /><span className="break-all">{w.url}</span></div>
                <p className="text-xs text-muted-foreground">
                  {w.status === "blocked" ? explainPolicy(w.source_policy_status === "approved" ? "blocked" : w.source_policy_status, w.status_reason) : w.status_reason}
                  {" · "}last success {fmtRelative(w.last_success_at)}
                </p>
              </li>
            ))}
          </ul>
        )}
        <Link href={`/orgs/${orgId}/watchlist`} className="mt-3 inline-block text-sm text-primary underline-offset-4 hover:underline">Open watchlist</Link>
      </CardContent>
    </Card>
  );
}
