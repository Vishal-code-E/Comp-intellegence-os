"use client";
import * as Menu from "@radix-ui/react-dropdown-menu";
import * as React from "react";
import { cn } from "@/lib/utils";

export const DropdownMenu = Menu.Root;
export const DropdownMenuTrigger = Menu.Trigger;
export const DropdownMenuSeparator = ({ className }: { className?: string }) => (
  <Menu.Separator className={cn("my-1 h-px bg-line", className)} />
);
export const DropdownMenuLabel = ({ children }: { children: React.ReactNode }) => (
  <Menu.Label className="px-2.5 py-1.5 text-[0.75rem] tracking-[0.06em] text-steel">{children}</Menu.Label>
);

export function DropdownMenuContent({ children, align = "end", className }: { children: React.ReactNode; align?: "start" | "end"; className?: string }) {
  return (
    <Menu.Portal>
      <Menu.Content align={align} sideOffset={6}
        className={cn("z-50 min-w-52 rounded-xl border border-line bg-card p-1.5 text-ink shadow-[var(--shadow)]", className)}>
        {children}
      </Menu.Content>
    </Menu.Portal>
  );
}

export const DropdownMenuItem = React.forwardRef<HTMLDivElement, React.ComponentProps<typeof Menu.Item>>(
  ({ className, ...props }, ref) => (
    <Menu.Item ref={ref} className={cn("flex cursor-default select-none items-center gap-2.5 rounded-lg px-2.5 py-2 text-[0.92rem] outline-none data-[disabled]:opacity-50 data-[highlighted]:bg-hover [&_svg]:size-4 [&_svg]:text-steel", className)} {...props} />
  ),
);
DropdownMenuItem.displayName = "DropdownMenuItem";

export const DropdownMenuRadioGroup = Menu.RadioGroup;

/** A choice in a radio group; the current one shows a check. */
export const DropdownMenuRadioItem = React.forwardRef<HTMLDivElement, React.ComponentProps<typeof Menu.RadioItem>>(
  ({ className, children, ...props }, ref) => (
    <Menu.RadioItem ref={ref} className={cn("flex cursor-default select-none items-center gap-2.5 rounded-lg px-2.5 py-2 text-[0.92rem] outline-none data-[highlighted]:bg-hover data-[state=checked]:font-bold [&_svg]:size-4 [&_svg]:text-steel", className)} {...props}>
      {children}
      <Menu.ItemIndicator className="ml-auto text-cobalt">
        <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" className="!text-cobalt"><path d="m5 12 5 5 9-10" /></svg>
      </Menu.ItemIndicator>
    </Menu.RadioItem>
  ),
);
DropdownMenuRadioItem.displayName = "DropdownMenuRadioItem";
