import type { Schemas } from "@/lib/api/client";
import { Badge } from "./ui/badge";

export type WatchState = Schemas["WatchOut"]["status"];

type Meta = { label: string; tone: "neutral" | "info" | "success" | "warning" | "danger" | "muted"; help: string };

/** Every watch state from the contract, with words (never colour alone). */
export const WATCH_STATES: Record<WatchState, Meta> = {
  baseline_pending: { label: "Baseline pending", tone: "warning", help: "Waiting for the first successful check to record a baseline." },
  active: { label: "Active", tone: "success", help: "Checked on schedule." },
  paused: { label: "Paused", tone: "neutral", help: "Not checked until resumed." },
  blocked: { label: "Blocked", tone: "danger", help: "The site's policy or blocking stops collection. We never bypass it." },
  stale: { label: "Stale", tone: "warning", help: "No successful check for more than two intervals." },
  failed: { label: "Failed", tone: "danger", help: "Recent checks failed; we keep retrying on schedule." },
  quota_exhausted: { label: "Quota exhausted", tone: "warning", help: "No checks left this cycle; resumes at the next reset." },
  archived: { label: "Archived", tone: "muted", help: "No longer monitored." },
};

export function StatusBadge({ status, reason }: { status: WatchState; reason?: string | null }) {
  const meta = WATCH_STATES[status];
  return (
    <Badge tone={meta.tone} title={reason ? `${meta.help} ${reason}` : meta.help} data-state={status}>
      {meta.label}
    </Badge>
  );
}
