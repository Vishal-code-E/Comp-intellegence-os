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
        className={cn("z-50 min-w-52 rounded-xl border border-line bg-white p-1.5 text-ink shadow-[0_16px_50px_#0c2b5124]", className)}>
        {children}
      </Menu.Content>
    </Menu.Portal>
  );
}

export const DropdownMenuItem = React.forwardRef<HTMLDivElement, React.ComponentProps<typeof Menu.Item>>(
  ({ className, ...props }, ref) => (
    <Menu.Item ref={ref} className={cn("flex cursor-default select-none items-center gap-2.5 rounded-lg px-2.5 py-2 text-[0.92rem] outline-none data-[disabled]:opacity-50 data-[highlighted]:bg-mist [&_svg]:size-4 [&_svg]:text-steel", className)} {...props} />
  ),
);
DropdownMenuItem.displayName = "DropdownMenuItem";
