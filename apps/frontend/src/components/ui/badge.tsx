import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

/** The handoff's `.flag`: status words on a light tint (never colour alone). */
export const badgeVariants = cva(
  "inline-flex items-center gap-1 whitespace-nowrap rounded-md px-[9px] py-1 text-[0.79rem] font-bold leading-[1.2] [&_svg]:size-3.5",
  {
    variants: {
      tone: {
        info: "bg-[#e9efff] text-[#2751bb]",
        success: "bg-[#def6ee] text-[#08674e]",
        warning: "bg-[#fff2da] text-[#8b4f02]",
        danger: "bg-[#ffebef] text-[#a23047]",
        neutral: "bg-[#eef1f6] text-[#465670]",
        muted: "border border-line bg-white font-normal text-steel",
      },
    },
    defaultVariants: { tone: "neutral" },
  },
);

export function Badge({ className, tone, ...props }: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}
