"use client";
import { Archive, Pause, Play, RefreshCw } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { toast } from "sonner";
import { GatedButton } from "@/components/role-gate";
import { RenderNote } from "@/components/render-note";
import { useOrgCtx } from "@/components/shell/org-context";
import { StatusBadge, WATCH_STATES, type WatchState } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Td } from "@/components/ui/table";
import type { Schemas } from "@/lib/api/client";
import { PAGE_TYPE_LABEL } from "@/lib/discovery";
import { hostOf } from "@/lib/events";
import { explainPolicy } from "@/lib/explain";
import { fmtDate, fmtDateTime, fmtInterval, fmtRelative } from "@/lib/format";
import { useManualCheck, useUpdateWatch } from "@/lib/queries";

export const CHECKABLE: WatchState[] = ["active", "baseline_pending", "stale", "failed", "quota_exhausted"];
type Watch = Schemas["WatchOut"];

export function nextCheck(w: Watch, usage?: Schemas["UsageOut"]) {
  if (w.status === "paused" || w.status === "blocked" || w.status === "archived") return "Not scheduled";
  if (w.status === "quota_exhausted" || usage?.quota_exhausted) return `After reset (${fmtDate(usage?.next_reset)})`;
  return fmtRelative(w.next_due_at);
}

function policyStoppedFor(w: Watch) {
  return w.status === "blocked" || (w.source_policy_status !== "approved" && w.source_policy_status !== "paused");
}

/** Why a page is not active, in words (blocking is never bypassed). */
export function StateReason({ w }: { w: Watch }) {
  const operatorPaused = w.source_policy_status === "paused";
  const renderProblem = !!w.render_status && w.render_status !== "rendered" && !policyStoppedFor(w);
  const policyStopped = w.status === "blocked" || (w.source_policy_status !== "approved" && !operatorPaused);
  if (!((policyStopped || operatorPaused || w.status_reason) && w.status !== "active" && !renderProblem)) return null;
  return (
    <p className="mt-1.5 max-w-64 text-[0.8rem] text-steel" data-testid="state-reason">
      {policyStopped ? explainPolicy(w.source_policy_status === "approved" ? "blocked" : w.source_policy_status, w.status_reason)
        : operatorPaused ? explainPolicy("paused", w.status_reason) : w.status_reason}
      {policyStopped && <span className="block">There is no override.</span>}
    </p>
  );
}

/** Check now, pause or resume, archive. The API re-checks role and quota. */
export function WatchActions({ w, usage, compact = false }: { w: Watch; usage?: Schemas["UsageOut"]; compact?: boolean }) {
  const { orgId, role, readOnly } = useOrgCtx();
  const check = useManualCheck(orgId);
  const update = useUpdateWatch(orgId);
  const [confirm, setConfirm] = React.useState(false);
  const remaining = usage?.checks.remaining ?? null;
  const operatorPaused = w.source_policy_status === "paused";
  const policyStopped = w.status === "blocked" || (w.source_policy_status !== "approved" && !operatorPaused);
  const checkBlockedReason =
    remaining === 0 || usage?.quota_exhausted ? "No checks left this cycle."
      : !CHECKABLE.includes(w.status) || w.source_policy_status !== "approved" ? `Can't check a ${WATCH_STATES[w.status].label.toLowerCase()} page.`
      : null;

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
      <GatedButton role={role} action="runChecks" readOnly={readOnly} size="sm" variant="outline"
        disabled={!!checkBlockedReason || check.isPending} disabledReason={checkBlockedReason}
        onClick={() => check.mutate(w.id, { onSuccess: (r) => toast.success(r.status === "completed" ? "Check completed" : "Check queued", { description: `Job ${r.job_id}` }) })}>
        <RefreshCw aria-hidden className={check.isPending ? "animate-spin" : undefined} />
        {/* Name starts with the visible text (WCAG 2.5.3): "Check now for <url> (12 left)". */}
        Check now<span className="sr-only"> for {w.url}</span>
        {remaining !== null && <span className={compact ? "sr-only" : "font-normal text-steel"}> ({remaining} left)</span>}
      </GatedButton>
      {w.status === "paused" ? (
        <GatedButton role={role} action="manageWatches" readOnly={readOnly} size="sm" variant="text"
          disabled={operatorPaused || update.isPending} disabledReason={operatorPaused ? "Paused by our operators; resumes automatically." : null}
          aria-label={`Resume ${w.url}`} onClick={() => update.mutate({ watchId: w.id, body: { status: "active" } })}>
          <Play aria-hidden /> Resume
        </GatedButton>
      ) : w.status !== "archived" && !policyStopped && (
        <GatedButton role={role} action="manageWatches" readOnly={readOnly} size="sm" variant="text" disabled={update.isPending}
          aria-label={`Pause ${w.url}`} onClick={() => update.mutate({ watchId: w.id, body: { status: "paused" } })}>
          <Pause aria-hidden /> Pause
        </GatedButton>
      )}
      {w.status !== "archived" && (
        <GatedButton role={role} action="manageWatches" readOnly={readOnly} size="sm" variant="danger"
          aria-label={`Archive ${w.url}`} onClick={() => setConfirm(true)}>
          <Archive aria-hidden /> Archive
        </GatedButton>
      )}
      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent title="Archive this page?" description="It stops being monitored and frees an active page slot. Past events and evidence stay in your feed.">
          <div className="flex justify-end gap-3">
            <DialogClose asChild><Button variant="outline">Cancel</Button></DialogClose>
            <Button variant="destructive" disabled={update.isPending}
              onClick={() => update.mutate({ watchId: w.id, body: { status: "archived" } }, { onSuccess: () => setConfirm(false) })}>
              Archive page
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export function WatchRow({ w, competitor, usage }: { w: Watch; competitor: string; usage?: Schemas["UsageOut"] }) {
  const { orgId } = useOrgCtx();
  return (
    <tr data-testid="watch-row" data-watch-id={w.id}>
      <Td className="min-w-[180px] max-w-[300px]">
        <Link href={`/orgs/${orgId}/watchlist/${w.id}`} className="font-bold text-ink hover:text-cobalt">
          {competitor}<span className="sr-only">: page history for {w.url}</span>
        </Link>
        <a href={w.url} target="_blank" rel="noreferrer noopener" className="mt-0.5 block break-all text-[0.84rem] font-normal text-steel hover:text-cobalt">
          {hostOf(w.url)}
        </a>
        <span className="block text-[0.8rem] text-steel">{PAGE_TYPE_LABEL[w.page_type]}</span>
      </Td>
      <Td className="min-w-[190px]">
        <StatusBadge status={w.status} reason={w.status_reason} />
        <StateReason w={w} />
        <RenderNote status={w.render_status} />
      </Td>
      <Td className="whitespace-nowrap"><span title={fmtDateTime(w.last_success_at)}>{w.last_success_at ? fmtRelative(w.last_success_at) : "No successful check yet"}</span></Td>
      <Td className="whitespace-nowrap">{nextCheck(w, usage)}</Td>
      <Td className="whitespace-nowrap">{fmtInterval(w.interval_seconds)}</Td>
      <Td className="min-w-[250px]"><WatchActions w={w} usage={usage} /></Td>
    </tr>
  );
}
