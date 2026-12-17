"use client";
import * as Menu from "@radix-ui/react-dropdown-menu";
import * as React from "react";
import { cn } from "@/lib/utils";

export const DropdownMenu = Menu.Root;
export const DropdownMenuTrigger = Menu.Trigger;
export const DropdownMenuSeparator = ({ className }: { className?: string }) => (
  <Menu.Separator className={cn("my-1 h-px bg-border", className)} />
);
export const DropdownMenuLabel = ({ children }: { children: React.ReactNode }) => (
  <Menu.Label className="px-2 py-1.5 text-xs text-muted-foreground">{children}</Menu.Label>
);

export function DropdownMenuContent({ children, align = "end" }: { children: React.ReactNode; align?: "start" | "end" }) {
  return (
    <Menu.Portal>
      <Menu.Content align={align} sideOffset={6} className="z-50 min-w-48 rounded-md border bg-card p-1 shadow-md">
        {children}
      </Menu.Content>
    </Menu.Portal>
  );
}

export const DropdownMenuItem = React.forwardRef<HTMLDivElement, React.ComponentProps<typeof Menu.Item>>(
  ({ className, ...props }, ref) => (
    <Menu.Item ref={ref} className={cn("flex cursor-default select-none items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-muted data-[disabled]:opacity-50 [&_svg]:size-4", className)} {...props} />
  ),
);
DropdownMenuItem.displayName = "DropdownMenuItem";
