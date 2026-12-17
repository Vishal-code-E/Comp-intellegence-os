"use client";
import { Archive, Pause, Play, Plus, RefreshCw } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { toast } from "sonner";
import { GatedButton } from "@/components/role-gate";
import { EmptyBlock, QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { StatusBadge, WATCH_STATES, type WatchState } from "@/components/status-badge";
import { RenderNote } from "@/components/render-note";
import { QuotaBanner } from "@/components/usage/quota-banner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, Select } from "@/components/ui/input";
import { Table, TBody, Td, Th, THead } from "@/components/ui/table";
import type { Schemas } from "@/lib/api/client";
import { explainPolicy } from "@/lib/explain";
import { fmtDate, fmtDateTime, fmtInterval, fmtRelative } from "@/lib/format";
import { useCompetitors, useManualCheck, useUpdateWatch, useUsage, useWatches } from "@/lib/queries";

const CHECKABLE: WatchState[] = ["active", "baseline_pending", "stale", "failed", "quota_exhausted"];
type Watch = Schemas["WatchOut"];

function nextCheck(w: Watch, usage?: Schemas["UsageOut"]) {
  if (w.status === "paused" || w.status === "blocked" || w.status === "archived") return "Not scheduled";
  if (w.status === "quota_exhausted" || usage?.quota_exhausted) return `After reset (${fmtDate(usage?.next_reset)})`;
  return fmtRelative(w.next_due_at);
}

function policyStoppedFor(w: Watch) {
  return w.status === "blocked" || (w.source_policy_status !== "approved" && w.source_policy_status !== "paused");
}

function WatchRow({ w, competitor, usage }: { w: Watch; competitor: string; usage?: Schemas["UsageOut"] }) {
  const { orgId, role, readOnly } = useOrgCtx();
  const check = useManualCheck(orgId);
  const update = useUpdateWatch(orgId);
  const [confirm, setConfirm] = React.useState(false);
  const remaining = usage?.checks.remaining ?? null;
  const operatorPaused = w.source_policy_status === "paused";
  // Render outcomes have their own note below the badge; don't repeat them.
  const renderProblem = !!w.render_status && w.render_status !== "rendered" && !policyStoppedFor(w);
  const policyStopped = w.status === "blocked" || (w.source_policy_status !== "approved" && !operatorPaused);
  const checkBlockedReason =
    remaining === 0 || usage?.quota_exhausted ? "No checks left this cycle."
      : !CHECKABLE.includes(w.status) || w.source_policy_status !== "approved" ? `Can't check a ${WATCH_STATES[w.status].label.toLowerCase()} page.`
      : null;

  return (
    <tr data-testid="watch-row" data-watch-id={w.id}>
      <Td>
        <div className="font-medium">{competitor}</div>
        <a href={w.url} target="_blank" rel="noreferrer noopener" className="break-all text-xs text-primary underline-offset-2 hover:underline">{w.url}</a>
      </Td>
      <Td>
        <StatusBadge status={w.status} reason={w.status_reason} />
        {(policyStopped || operatorPaused || w.status_reason) && w.status !== "active" && !renderProblem && (
          <p className="mt-1 max-w-64 text-xs text-muted-foreground" data-testid="state-reason">
            {policyStopped ? explainPolicy(w.source_policy_status === "approved" ? "blocked" : w.source_policy_status, w.status_reason)
              : operatorPaused ? explainPolicy("paused", w.status_reason) : w.status_reason}
            {policyStopped && <span className="block">We don&apos;t bypass robots or blocking: there is no override.</span>}
          </p>
        )}
        <RenderNote status={w.render_status} />
      </Td>
      <Td><span title={fmtDateTime(w.last_success_at)}>{w.last_success_at ? fmtRelative(w.last_success_at) : "No successful check yet"}</span></Td>
      <Td>{nextCheck(w, usage)}</Td>
      <Td>{fmtInterval(w.interval_seconds)}</Td>
      <Td>
        <div className="flex flex-wrap items-start gap-1.5">
          <GatedButton role={role} action="runChecks" readOnly={readOnly} size="sm" variant="outline"
            disabled={!!checkBlockedReason || check.isPending} disabledReason={checkBlockedReason}
            aria-label={`Check ${w.url} now${remaining !== null ? `, ${remaining} checks left` : ""}`}
            onClick={() => check.mutate(w.id, { onSuccess: (r) => toast.success(r.status === "completed" ? "Check completed" : "Check queued", { description: `Job ${r.job_id}` }) })}>
            <RefreshCw aria-hidden className={check.isPending ? "animate-spin" : undefined} />
            Check now{remaining !== null && <span className="text-muted-foreground">({remaining} left)</span>}
          </GatedButton>
          {w.status === "paused" ? (
            <GatedButton role={role} action="manageWatches" readOnly={readOnly} size="sm" variant="ghost"
              disabled={operatorPaused || update.isPending} disabledReason={operatorPaused ? "Paused by our operators; resumes automatically." : null}
              aria-label={`Resume ${w.url}`} onClick={() => update.mutate({ watchId: w.id, body: { status: "active" } })}>
              <Play aria-hidden /> Resume
            </GatedButton>
          ) : w.status !== "archived" && !policyStopped && (
            <GatedButton role={role} action="manageWatches" readOnly={readOnly} size="sm" variant="ghost" disabled={update.isPending}
              aria-label={`Pause ${w.url}`} onClick={() => update.mutate({ watchId: w.id, body: { status: "paused" } })}>
              <Pause aria-hidden /> Pause
            </GatedButton>
          )}
          <GatedButton role={role} action="manageWatches" readOnly={readOnly} size="sm" variant="ghost"
            aria-label={`Archive ${w.url}`} onClick={() => setConfirm(true)}>
            <Archive aria-hidden /> Archive
          </GatedButton>
        </div>
        <Dialog open={confirm} onOpenChange={setConfirm}>
          <DialogContent title="Archive this page?" description="It stops being monitored and frees an active page slot. Past events stay in your feed.">
            <div className="flex justify-end gap-2">
              <DialogClose asChild><Button variant="outline">Cancel</Button></DialogClose>
              <Button variant="destructive" onClick={() => update.mutate({ watchId: w.id, body: { status: "archived" } }, { onSuccess: () => setConfirm(false) })}>
                Archive
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      </Td>
    </tr>
  );
}

export default function WatchlistPage() {
  const { orgId } = useOrgCtx();
  const watches = useWatches(orgId);
  const competitors = useCompetitors(orgId);
  const usage = useUsage(orgId);
  const [filter, setFilter] = React.useState<"" | WatchState>("");
  const names = new Map((competitors.data ?? []).map((c) => [c.id, c.name]));

  return (
    <>
      <PageHeader
        title="Watchlist"
        description={usage.data ? `${usage.data.checks.remaining ?? 0} of ${usage.data.checks.limit ?? 0} checks left this cycle · resets ${fmtDate(usage.data.next_reset)}` : "Pages you monitor and their health."}
        actions={<Button asChild><Link href={`/orgs/${orgId}/setup`}><Plus aria-hidden /> Add pages</Link></Button>}
      />
      {usage.data && <QuotaBanner usage={usage.data} />}
      <QueryState query={watches} loadingLabel="Loading watchlist"
        isEmpty={(d) => d.filter((w) => w.status !== "archived").length === 0}
        empty={<EmptyBlock title="No pages monitored yet"><Link className="text-primary underline" href={`/orgs/${orgId}/setup`}>Add a competitor&apos;s pricing page</Link> to start.</EmptyBlock>}>
        {(list) => {
          const visible = list.filter((w) => w.status !== "archived" && (!filter || w.status === filter));
          return (
            <div className="grid gap-3">
              <div className="w-56">
                <Field label="Filter by state" htmlFor="state-filter">
                  <Select id="state-filter" value={filter} onChange={(e) => setFilter(e.target.value as WatchState | "")}>
                    <option value="">All states</option>
                    {(Object.keys(WATCH_STATES) as WatchState[]).filter((s) => s !== "archived").map((s) => (
                      <option key={s} value={s}>{WATCH_STATES[s].label}</option>
                    ))}
                  </Select>
                </Field>
              </div>
              <Table caption="Monitored pages">
                <THead><tr><Th>Page</Th><Th>State</Th><Th>Last successful observation</Th><Th>Next check</Th><Th>Interval</Th><Th>Actions</Th></tr></THead>
                <TBody>
                  {visible.map((w) => <WatchRow key={w.id} w={w} competitor={names.get(w.competitor_id) ?? "—"} usage={usage.data} />)}
                </TBody>
              </Table>
              {visible.length === 0 && <p className="text-sm text-muted-foreground">No pages in this state.</p>}
            </div>
          );
        }}
      </QueryState>
    </>
  );
}
