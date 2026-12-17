import { Ban, CircleCheck, CircleDashed, CircleOff, CirclePause, Clock3, Gauge, TriangleAlert } from "lucide-react";
import type { Schemas } from "@/lib/api/client";
import { Badge } from "./ui/badge";

export type WatchState = Schemas["WatchOut"]["status"];

type Meta = { label: string; tone: "neutral" | "info" | "success" | "warning" | "danger" | "muted"; icon: typeof CircleCheck; help: string };

/** Every watch state from the contract, with text (never colour alone). */
export const WATCH_STATES: Record<WatchState, Meta> = {
  baseline_pending: { label: "Baseline pending", tone: "info", icon: CircleDashed, help: "Waiting for the first successful check to record a baseline." },
  active: { label: "Active", tone: "success", icon: CircleCheck, help: "Checked on schedule." },
  paused: { label: "Paused", tone: "neutral", icon: CirclePause, help: "Not checked until resumed." },
  blocked: { label: "Blocked", tone: "danger", icon: Ban, help: "The site's policy or blocking stops collection. We never bypass it." },
  stale: { label: "Stale", tone: "warning", icon: Clock3, help: "No successful check for more than two intervals." },
  failed: { label: "Failed", tone: "danger", icon: TriangleAlert, help: "Recent checks failed; we keep retrying on schedule." },
  quota_exhausted: { label: "Quota exhausted", tone: "warning", icon: Gauge, help: "No checks left this cycle; resumes at the next reset." },
  archived: { label: "Archived", tone: "muted", icon: CircleOff, help: "No longer monitored." },
};

export function StatusBadge({ status, reason }: { status: WatchState; reason?: string | null }) {
  const meta = WATCH_STATES[status];
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} title={reason ? `${meta.help} ${reason}` : meta.help} data-state={status}>
      <Icon aria-hidden />
      {meta.label}
    </Badge>
  );
}
