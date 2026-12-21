import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * Compeior buttons (`.btn` in the design handoff). `default` is the
 * cobalt primary; `outline` the white secondary; `text` and `danger` are
 * the inline link-style actions used in tables. `white`, `glass` and `lift`
 * are the marketing variants.
 */
export const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-control font-bold tracking-[-0.01em] transition-[background,color,box-shadow,transform] duration-150 disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "border border-transparent bg-cobalt text-primary-foreground hover:-translate-y-px hover:bg-cobalt-deep hover:shadow-[0_3px_14px_#1234821a]",
        destructive: "border border-transparent bg-danger text-destructive-foreground hover:brightness-95",
        outline: "border border-line bg-card text-ink hover:bg-hover",
        secondary: "border border-line bg-mist text-ink hover:bg-hover",
        ghost: "font-normal text-body hover:bg-mist hover:text-ink",
        link: "px-0 text-cobalt hover:underline",
        text: "min-h-0 px-0 py-0.5 text-cobalt hover:underline",
        danger: "min-h-0 px-0 py-0.5 text-alert hover:underline",
        white: "bg-white text-ink hover:-translate-y-0.5 hover:shadow-[0_6px_18px_#08192e25]",
        glass: "sm-glass hover:-translate-y-0.5 hover:shadow-[0_6px_18px_#08192e25]",
        chip: "border border-line bg-card font-normal text-body hover:bg-hover",
        lift: "bg-cobalt text-white hover:-translate-y-0.5 hover:bg-cobalt-deep hover:shadow-[0_6px_18px_#08192e25]",
      },
      size: {
        default: "min-h-10 px-4 py-2 text-[0.92rem]",
        sm: "min-h-8 rounded-lg px-3 text-[0.84rem]",
        lg: "min-h-11 px-[17px] py-2.5 text-[0.94rem]",
        icon: "size-10",
        toolbar: "min-h-9 gap-[7px] rounded-lg px-3 text-[0.86rem]",
        hero: "min-h-[49px] gap-[9px] px-[22px] text-base [&_svg]:size-[17px]",
      },
    },
    compoundVariants: [
      { variant: ["text", "danger", "link"], size: ["default", "sm", "lg"], className: "min-h-0 px-0" },
    ],
    defaultVariants: { variant: "default", size: "default" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return <Comp className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props} />;
  },
);
Button.displayName = "Button";
