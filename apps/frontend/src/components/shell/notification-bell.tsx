"use client";
import { Bell } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";
import { fmtRelative } from "@/lib/format";
import { useInbox, useMarkRead } from "@/lib/queries";
import { cn } from "@/lib/utils";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "../ui/dropdown-menu";

/**
 * In-app notifications for this workspace: confirmed changes for everyone,
 * usage and billing notices for Owners and Admins. Polled every minute and
 * when the tab regains focus; works without any email provider.
 */
export function NotificationBell({ orgId }: { orgId: string }) {
  const router = useRouter();
  const inbox = useInbox(orgId);
  const markRead = useMarkRead(orgId);
  const unread = inbox.data?.unread ?? 0;
  const items = inbox.data?.items ?? [];
  const label = unread ? `Notifications, ${unread} unread` : "Notifications";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" aria-label={label} title={label}
          className="relative grid size-10 place-items-center rounded-full border border-line bg-card text-steel hover:bg-hover hover:text-ink">
          <Bell aria-hidden className="size-5" strokeWidth={1.85} />
          {unread > 0 && (
            <span aria-hidden className="absolute -right-1 -top-1 grid min-w-5 place-items-center rounded-full bg-cobalt px-1 text-[0.7rem] font-bold leading-5 text-white">
              {unread > 99 ? "99+" : unread}
            </span>
          )}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-[340px] max-w-[92vw]">
        <DropdownMenuLabel>NOTIFICATIONS</DropdownMenuLabel>
        {items.length === 0 && (
          <p className="px-3 py-4 text-[0.9rem] text-steel">
            {inbox.isLoading ? "Loading…" : "Nothing yet. Confirmed changes and plan notices show up here."}
          </p>
        )}
        <div className="max-h-[60vh] overflow-y-auto">
          {items.map((n) => (
            <DropdownMenuItem key={n.id} onSelect={() => {
              if (!n.read) markRead.mutate([n.id]);
              if (n.link) router.push(n.link);
            }} className="items-start gap-2.5 py-2.5">
              <span aria-hidden className={cn("mt-2 size-2 shrink-0 rounded-full", n.read ? "bg-transparent" : "bg-cobalt")} />
              <span className="grid min-w-0 gap-0.5">
                <span className={cn("text-[0.92rem] leading-snug", !n.read && "font-bold")}>
                  {n.title}{!n.read && <span className="sr-only"> (unread)</span>}
                </span>
                {n.body && <span className="text-[0.84rem] text-steel">{n.body}</span>}
                <span className="text-[0.78rem] text-steel">{fmtRelative(n.created_at)}</span>
              </span>
            </DropdownMenuItem>
          ))}
        </div>
        {unread > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => markRead.mutate(undefined)}>Mark all as read</DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
