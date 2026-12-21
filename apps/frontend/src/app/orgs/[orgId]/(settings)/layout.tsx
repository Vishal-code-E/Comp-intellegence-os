"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";
import { useOrgCtx } from "@/components/shell/org-context";
import { settingsTabs } from "@/components/shell/org-shell";
import { CompeiorIcon } from "@/design/compeior/react/CompeiorIcon";
import { cn } from "@/lib/utils";

/**
 * Settings groups the workspace pages (general, team, usage, billing, audit)
 * behind one sidebar entry. The route group keeps their URLs unchanged, so
 * Stripe return URLs, banners and bookmarks still work.
 */
export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  const { orgId, role } = useOrgCtx();
  const pathname = usePathname();
  const tabs = settingsTabs(orgId, role);
  return (
    <>
      <nav aria-label="Settings" className="sm-no-print -mx-1 overflow-x-auto">
        <ul className="flex min-w-max gap-1 border-b border-line px-1">
          {tabs.map((t) => {
            const active = pathname === t.href || pathname.startsWith(`${t.href}/`);
            return (
              <li key={t.href}>
                <Link href={t.href} aria-current={active ? "page" : undefined}
                  className={cn("-mb-px flex items-center gap-2 border-b-2 px-3 py-2.5 text-[0.92rem] hover:no-underline",
                    active ? "border-cobalt font-bold text-cobalt" : "border-transparent text-steel hover:text-foreground")}>
                  <CompeiorIcon name={t.icon} size={18} />
                  {t.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      {children}
    </>
  );
}
