import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

export const SETUP_STEPS = ["Workspace", "Find pages", "Select", "Confirm"] as const;

/** Setup progress (the handoff's `.steps`). */
export function Steps({ at, steps = SETUP_STEPS }: { at: number; steps?: readonly string[] }) {
  return (
    <ol aria-label="Setup progress" className="mb-6 flex items-start justify-between gap-1.5">
      {steps.map((label, i) => (
        <li key={label} aria-current={i === at ? "step" : undefined}
          className={cn("flex flex-col items-center gap-[7px] text-center text-[0.78rem] phone:flex-row phone:text-[0.88rem]",
            i <= at ? "text-cobalt" : "text-steel")}>
          <i className={cn("grid size-[26px] shrink-0 place-items-center rounded-full not-italic",
            i <= at ? "bg-cobalt text-primary-foreground" : "border border-line bg-card")}>
            {i < at ? <Check aria-hidden className="size-4" /> : i + 1}
          </i>
          {label}{i < at && <span className="sr-only"> (done)</span>}
        </li>
      ))}
    </ol>
  );
}
