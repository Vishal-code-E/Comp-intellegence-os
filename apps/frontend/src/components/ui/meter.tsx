import { cn } from "@/lib/utils";

/** Labelled usage bar (role=meter). Tone shifts at 70% and 90%. */
export function Meter({ label, used, limit, className }: { label: string; used: number; limit: number | null; className?: string }) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  const tone = pct >= 100 ? "bg-red-600 dark:bg-red-500" : pct >= 90 ? "bg-orange-600 dark:bg-orange-500" : pct >= 70 ? "bg-amber-500" : "bg-primary";
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={limit ?? 0}
      aria-valuenow={used}
      aria-valuetext={limit === null ? `${used} used, no allowance` : `${used} of ${limit} used`}
      className={cn("h-2 w-full overflow-hidden rounded-full bg-muted", className)}
    >
      <div className={cn("h-full rounded-full transition-all", tone)} style={{ width: `${pct}%` }} />
    </div>
  );
}
