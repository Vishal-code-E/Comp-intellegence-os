import { cn } from "@/lib/utils";

/** Labelled usage bar (role=meter). Amber from 90%, red when full. */
export function Meter({ label, used, limit, className }: { label: string; used: number; limit: number | null; className?: string }) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  const tone = limit !== null && used >= limit && limit > 0 ? "bg-alert" : pct >= 90 ? "bg-[#d98a10]" : "bg-cobalt";
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={limit ?? 0}
      aria-valuenow={used}
      aria-valuetext={limit === null ? `${used} used, no allowance` : `${used} of ${limit} used`}
      className={cn("h-2.5 w-full overflow-hidden rounded-md bg-[#e9eff7]", className)}
    >
      <div className={cn("h-full rounded-md transition-[width] duration-300", tone)} style={{ width: `${pct}%` }} />
    </div>
  );
}

/** Label, figures and bar (the handoff's `.meter`). */
export function MeterRow({ label, used, limit, note }: { label: string; used: number; limit: number | null; note?: React.ReactNode }) {
  const over = limit !== null && used > limit;
  return (
    <div className="grid gap-2 text-[0.87rem] tablet:text-[0.95rem]">
      <div className="flex items-baseline justify-between gap-3">
        <b>{label}</b>
        <span className="tabular-nums">{used.toLocaleString("en-US")} / {limit === null ? "—" : limit.toLocaleString("en-US")}</span>
      </div>
      <Meter label={label} used={used} limit={limit} />
      {over && <small className="text-alert">Over capacity by {(used - (limit ?? 0)).toLocaleString("en-US")}</small>}
      {note && !over && <small className="text-steel">{note}</small>}
    </div>
  );
}
