import type { Schemas } from "@/lib/api/client";
import { fmtDate } from "@/lib/format";
import { Alert } from "../ui/alert";

/** Quota alerts at 70 / 90 / 100% of the cycle's logical checks. */
export function quotaLevel(usage: Schemas["UsageOut"]): 0 | 70 | 90 | 100 {
  const pct = usage.checks.percent_used ?? (usage.quota_exhausted ? 100 : 0);
  if (usage.quota_exhausted || pct >= 100) return 100;
  if (pct >= 90) return 90;
  if (pct >= 70) return 70;
  return 0;
}

export function QuotaBanner({ usage }: { usage: Schemas["UsageOut"] }) {
  const level = quotaLevel(usage);
  const { used, limit, remaining } = usage.checks;
  const reset = fmtDate(usage.next_reset);
  if (level === 100) {
    return (
      <Alert tone="danger" title="Quota exhausted: new checks are paused" className="sm-no-print">
        All {limit ?? 0} checks for this cycle are used. Checks resume on {reset}. You can still read your feed and evidence.
        Add checks or upgrade under Billing.
      </Alert>
    );
  }
  if (level === 0) return null;
  return (
    <Alert tone="warning" title={`${level}% of this cycle's checks used`} className="sm-no-print">
      {used} of {limit} used, {remaining} left until {reset}.
    </Alert>
  );
}
