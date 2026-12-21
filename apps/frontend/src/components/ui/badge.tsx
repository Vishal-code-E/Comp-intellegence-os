import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

/** The handoff's `.flag`: status words on a light tint (never colour alone). */
export const badgeVariants = cva(
  "inline-flex items-center gap-1 whitespace-nowrap rounded-md px-[9px] py-1 text-[0.79rem] font-bold leading-[1.2] [&_svg]:size-3.5",
  {
    variants: {
      tone: {
        info: "bg-selected text-cobalt",
        success: "bg-positive-soft text-positive",
        warning: "bg-warning-soft text-warning",
        danger: "bg-danger-soft text-danger",
        neutral: "bg-hover text-body",
        muted: "border border-line bg-card font-normal text-steel",
      },
    },
    defaultVariants: { tone: "neutral" },
  },
);

export function Badge({ className, tone, ...props }: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}
