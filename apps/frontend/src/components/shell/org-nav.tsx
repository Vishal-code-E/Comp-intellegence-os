"use client";
import { Activity, CreditCard, Eye, PlusCircle, Users } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const ITEMS = [
  { href: "watchlist", label: "Watchlist", icon: Eye },
  { href: "feed", label: "Intelligence feed", icon: Activity },
  { href: "usage", label: "Usage & billing", icon: CreditCard },
  { href: "team", label: "Team", icon: Users },
  { href: "setup", label: "Add competitor", icon: PlusCircle },
];

export function OrgNav({ orgId }: { orgId: string }) {
  const pathname = usePathname();
  return (
    <nav aria-label="Workspace" className="flex gap-1 overflow-x-auto border-b md:flex-col md:border-b-0 md:border-r md:pr-4">
      {ITEMS.map(({ href, label, icon: Icon }) => {
        const url = `/orgs/${orgId}/${href}`;
        const active = pathname.startsWith(url);
        return (
          <Link key={href} href={url} aria-current={active ? "page" : undefined}
            className={cn("flex items-center gap-2 whitespace-nowrap rounded-md px-3 py-2 text-sm hover:bg-muted",
              active ? "bg-muted font-medium" : "text-muted-foreground")}>
            <Icon className="size-4" aria-hidden />{label}
          </Link>
        );
      })}
    </nav>
  );
}
