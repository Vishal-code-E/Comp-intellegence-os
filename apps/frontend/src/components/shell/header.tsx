"use client";
import { ChevronsUpDown, LogOut, Plus, Settings2, UserRound } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { Schemas } from "@/lib/api/client";
import { useLogout } from "@/lib/queries";
import { ROLE_LABEL } from "@/lib/roles";
import { ThemeToggle } from "../theme-toggle";
import { Button } from "../ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "../ui/dropdown-menu";
import { RoleBadge } from "./role-badge";

export function AppHeader({ me, orgId }: { me: Schemas["MeOut"]; orgId?: string }) {
  const router = useRouter();
  const logout = useLogout();
  const current = me.memberships.find((m) => m.org_id === orgId);
  return (
    <header className="sticky top-0 z-30 border-b bg-background/95 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-4">
        <Link href="/" className="font-semibold">Comi</Link>
        {me.memberships.length > 0 && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="sm" aria-label={`Workspace: ${current?.org_name ?? "choose"}`}>
                <span className="max-w-40 truncate">{current?.org_name ?? "Choose workspace"}</span>
                <ChevronsUpDown aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuLabel>Workspaces</DropdownMenuLabel>
              {me.memberships.map((m) => (
                <DropdownMenuItem key={m.org_id} onSelect={() => router.push(`/orgs/${m.org_id}/watchlist`)}>
                  <span className="flex-1 truncate">{m.org_name}</span>
                  <span className="text-xs text-muted-foreground">{ROLE_LABEL[m.role]}</span>
                </DropdownMenuItem>
              ))}
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => router.push("/onboarding")}><Plus aria-hidden /> New workspace</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
        {current && <RoleBadge role={current.role} readOnly={current.status === "suspended"} />}
        <div className="ml-auto flex items-center gap-1">
          <ThemeToggle />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label={`Account menu for ${me.email}`}><UserRound aria-hidden /></Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuLabel>{me.email}</DropdownMenuLabel>
              {me.is_staff && (
                <DropdownMenuItem onSelect={() => router.push("/admin")}><Settings2 aria-hidden /> Operator console</DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => logout.mutate(undefined, { onSettled: () => window.location.assign("/login") })}>
                <LogOut aria-hidden /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </header>
  );
}
