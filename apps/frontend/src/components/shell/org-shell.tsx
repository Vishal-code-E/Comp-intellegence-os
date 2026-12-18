"use client";
import {
  Activity, Bookmark, ChevronsUpDown, CreditCard, Eye, FileText, Gauge, History, LayoutGrid, LifeBuoy, Plus,
  ScanSearch, Settings, ShieldCheck, Sparkles, Users,
} from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { useOrg } from "@/lib/queries";
import { ROLE_LABEL, type Role } from "@/lib/roles";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "../ui/dropdown-menu";
import { AppShell, type NavSection, SidebarAction } from "./app-shell";
import { RoleBadge } from "./role-badge";

/** Page names for the breadcrumb, keyed by the first path segment after the org. */
export const ORG_PAGES: Record<string, string> = {
  analyze: "Analyze",
  overview: "Overview",
  watchlist: "Watchlist",
  setup: "Find pages",
  feed: "Change feed",
  brief: "Weekly brief",
  saved: "Saved",
  team: "Team & invites",
  usage: "Usage",
  billing: "Billing",
  audit: "Audit log",
  settings: "Settings",
};

export function orgSections(orgId: string, role: Role): NavSection[] {
  const base = `/orgs/${orgId}`;
  const workspace: NavSection["items"] = [
    { href: `${base}/team`, label: "Team & invites", icon: Users },
    { href: `${base}/usage`, label: "Usage", icon: Gauge },
    { href: `${base}/billing`, label: "Billing", icon: CreditCard },
  ];
  // The audit log is readable by Owners and Admins only (the API enforces it),
  // including while suspended: reading never needs write access.
  if (role === "owner" || role === "admin") workspace.push({ href: `${base}/audit`, label: "Audit log", icon: History });
  workspace.push({ href: `${base}/settings`, label: "Settings", icon: Settings });
  return [
    {
      title: "Monitoring",
      items: [
        { href: `${base}/analyze`, label: "Analyze", icon: Sparkles },
        { href: `${base}/overview`, label: "Overview", icon: LayoutGrid },
        { href: `${base}/watchlist`, label: "Watchlist", icon: Eye },
        { href: `${base}/setup`, label: "Find pages", icon: ScanSearch },
        { href: `${base}/feed`, label: "Change feed", icon: Activity },
        { href: `${base}/brief`, label: "Weekly brief", icon: FileText },
        { href: `${base}/saved`, label: "Saved", icon: Bookmark },
      ],
    },
    { title: "Workspace", items: workspace },
  ];
}

function initials(name: string) {
  const words = name.trim().split(/\s+/);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || "W";
}

/** The sidebar workspace card doubles as the switcher (memberships come from the session). */
function WorkspaceCard({ me, orgId, orgName, role }: { me: Schemas["MeOut"]; orgId: string; orgName: string; role: Role }) {
  const router = useRouter();
  const org = useOrg(orgId);
  const plan = org.data?.plan?.name;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button"
          className="flex w-full items-center gap-[11px] rounded-xl border border-line p-3 text-left text-[0.9rem] hover:bg-mist">
          <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-[11px] bg-[#e8efff] text-[0.85rem] font-bold text-cobalt">
            {initials(orgName)}
          </span>
          <span className="grid min-w-0 flex-1">
            <span className="sr-only">Switch workspace. Current: </span>
            <b className="truncate text-ink">{orgName}</b>
            <span className="truncate text-[0.84rem] text-steel">{plan ? `${plan} plan` : ROLE_LABEL[role]}</span>
          </span>
          <ChevronsUpDown aria-hidden className="size-4 shrink-0 text-steel" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-[230px]">
        <DropdownMenuLabel>WORKSPACES</DropdownMenuLabel>
        {me.memberships.map((m) => (
          <DropdownMenuItem key={m.org_id} onSelect={() => router.push(`/orgs/${m.org_id}/analyze`)}
            aria-current={m.org_id === orgId ? "true" : undefined} className={m.org_id === orgId ? "font-bold" : undefined}>
            <span className="min-w-0 flex-1 truncate">{m.org_name}</span>
            <span className="text-[0.78rem] font-normal text-steel">{ROLE_LABEL[m.role]}</span>
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => router.push("/onboarding")}><Plus aria-hidden /> New workspace</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function OrgShell({ me, orgId, membership, children }: {
  me: Schemas["MeOut"]; orgId: string; membership: Schemas["MembershipSummary"]; children: React.ReactNode;
}) {
  const pathname = usePathname();
  const readOnly = membership.status === "suspended";
  const segment = pathname.split("/")[3] ?? "analyze";
  const page = ORG_PAGES[segment] ?? "Workspace";
  return (
    <AppShell
      me={me}
      sections={orgSections(orgId, membership.role)}
      card={<WorkspaceCard me={me} orgId={orgId} orgName={membership.org_name} role={membership.role} />}
      crumbs={[membership.org_name, page]}
      settingsHref={`/orgs/${orgId}/settings`}
      headerExtra={<RoleBadge role={membership.role} readOnly={readOnly} />}
      footer={
        <>
          {me.is_staff && <SidebarAction href="/admin" icon={ShieldCheck}>Operator console</SidebarAction>}
          <SidebarAction href="/contact" icon={LifeBuoy}>Contact support</SidebarAction>
        </>
      }
    >
      {children}
    </AppShell>
  );
}
