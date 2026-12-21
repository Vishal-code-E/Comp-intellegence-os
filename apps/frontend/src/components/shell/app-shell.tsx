"use client";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import {
  ChevronRight, LogOut, Menu, Monitor, Moon, PanelLeftClose, PanelLeftOpen, Settings, ShieldCheck, Sun, UserRound, X, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { useLogout } from "@/lib/queries";
import { useSidebarCollapsed } from "@/lib/sidebar";
import { type ThemePref, useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { CompeiorIcon, type CompeiorIconName } from "@/design/compeior/react/CompeiorIcon";
import { Brand } from "../brand/icon";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem,
  DropdownMenuSeparator, DropdownMenuTrigger,
} from "../ui/dropdown-menu";

/**
 * A sidebar entry. `icon` names a compeior design-system icon
 * (src/design/compeior/react/CompeiorIcon.ts). `also`: other paths under
 * which this item counts as the current page.
 */
export type NavItem = { href: string; label: string; icon: CompeiorIconName; exact?: boolean; also?: string[] };
export type NavSection = { title: string; items: NavItem[] };

export function isActive(pathname: string, item: Pick<NavItem, "href" | "exact" | "also">) {
  const under = (href: string) => pathname === href || pathname.startsWith(`${href}/`);
  if (item.exact) return pathname === item.href;
  return under(item.href) || (item.also ?? []).some(under);
}

/**
 * The design system's sidebar (`.cp-nav` in compeior.css): 46px rows, an
 * uppercase caption per group, and a current page marked by a leading bar,
 * a tinted surface and bold text. Rows are Next links, so routing, prefetch
 * and the permission-filtered sections from the caller are unchanged.
 *
 * `collapsible` (the desktop sidebar only) adds the toggle at the top. When
 * html[data-sidebar=collapsed], CSS in globals.css turns it into an icon rail;
 * labels stay in the accessibility tree and show as tooltips.
 */
function Sidebar({ sections, card, footer, onNavigate, collapsible }: {
  sections: NavSection[]; card?: React.ReactNode; footer?: React.ReactNode; onNavigate?: () => void; collapsible?: boolean;
}) {
  const pathname = usePathname();
  const [collapsed, toggle] = useSidebarCollapsed();
  const rail = collapsible && collapsed;
  return (
    <div className="cp-ui cp-nav h-full">
      <div className="sm-rail-top flex min-h-11 items-center gap-2">
        {/* Not `.cp-home`: its img rule would override the theme swap in <Brand>. */}
        <Link href="/app" aria-label="compeior home" className="sm-full-only mx-3 flex min-h-11 items-center rounded-control" onClick={onNavigate}>
          <Brand className="h-[30px]" />
        </Link>
        {collapsible && (
          <button type="button" onClick={toggle} aria-expanded={!collapsed} aria-controls="app-sidebar"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="sm-rail-toggle ml-auto grid size-10 shrink-0 place-items-center rounded-control text-steel hover:bg-hover hover:text-ink">
            {collapsed ? <PanelLeftOpen aria-hidden className="size-5" strokeWidth={1.85} /> : <PanelLeftClose aria-hidden className="size-5" strokeWidth={1.85} />}
          </button>
        )}
      </div>
      <nav aria-label="Primary" className="grid gap-5">
        {sections.filter((s) => s.items.length).map((section) => (
          <section key={section.title} aria-label={section.title}>
            <p className="cp-caption">{section.title}</p>
            {section.items.map((item) => (
              <Link key={item.href} href={item.href} className="cp-item" onClick={onNavigate} title={rail ? item.label : undefined}
                aria-current={isActive(pathname, item) ? "page" : undefined}>
                <CompeiorIcon name={item.icon} />
                <span className="min-w-0">{item.label}</span>
              </Link>
            ))}
          </section>
        ))}
      </nav>
      {(card || footer) && (
        <div className="sm-sidebar-foot mx-2.5 mt-auto grid gap-3 border-t border-line pt-5">
          {footer && <div className="grid gap-1.5">{footer}</div>}
          {card}
        </div>
      )}
    </div>
  );
}

/** A quiet bottom-of-sidebar link or button, styled as a sidebar row. */
export function SidebarAction({ href, onClick, icon, children }: {
  href?: string; onClick?: () => void; icon: CompeiorIconName | LucideIcon; children: React.ReactNode;
}) {
  const Icon = icon;
  // The design set has no help/support glyph, so a few footer actions may pass a lucide icon at the set's weight.
  const glyph = typeof Icon === "string"
    ? <CompeiorIcon name={Icon} />
    : <Icon aria-hidden className="size-[22px] shrink-0" strokeWidth={1.85} />;
  const [collapsed] = useSidebarCollapsed();
  const title = collapsed && typeof children === "string" ? children : undefined;
  return href
    ? <Link href={href} className="cp-item" title={title}>{glyph}<span>{children}</span></Link>
    : <button type="button" onClick={onClick} title={title} className="cp-item w-full border-0 bg-transparent text-left">{glyph}<span>{children}</span></button>;
}

export function AccountMenu({ me, settingsHref }: { me: Schemas["MeOut"]; settingsHref?: string }) {
  const router = useRouter();
  const logout = useLogout();
  const { pref, setPref } = useTheme();
  const initials = (me.display_name || me.email).slice(0, 1).toUpperCase();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" aria-label={`Account menu for ${me.email}`}
          className="grid size-10 place-items-center rounded-full border border-line bg-card text-[0.95rem] font-bold text-cobalt hover:bg-hover">
          {initials}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuLabel>{me.display_name ? `${me.display_name} · ${me.email}` : me.email}</DropdownMenuLabel>
        {settingsHref && <DropdownMenuItem onSelect={() => router.push(settingsHref)}><Settings aria-hidden /> Settings</DropdownMenuItem>}
        {me.is_staff && <DropdownMenuItem onSelect={() => router.push("/admin")}><ShieldCheck aria-hidden /> Operator console</DropdownMenuItem>}
        <DropdownMenuItem onSelect={() => router.push("/app")}><UserRound aria-hidden /> All workspaces</DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel>THEME</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={pref} onValueChange={(v) => setPref(v as ThemePref)}>
          <DropdownMenuRadioItem value="light"><Sun aria-hidden /> Light</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="dark"><Moon aria-hidden /> Dark</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="system"><Monitor aria-hidden /> System</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => logout.mutate(undefined, { onSettled: () => window.location.assign("/login") })}>
          <LogOut aria-hidden /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/**
 * Signed-in layout: the compeior sidebar, sticky on desktop (252px, 280px wide,
 * or a 72px icon rail when collapsed), that becomes a modal drawer below 980px
 * (focus trapped, Escape closes, focus returns to the menu button), a
 * breadcrumb header and a centred main column. `bare` drops the desktop
 * header for a full-canvas page (the Assistant) and keeps only the account menu,
 * top right; phones keep the header for the menu button. Authorization is
 * never decided here: the API checks every request.
 */
export function AppShell({ me, sections, card, footer, crumbs, headerExtra, settingsHref, bare, children }: {
  me: Schemas["MeOut"];
  sections: NavSection[];
  card?: React.ReactNode;
  footer?: React.ReactNode;
  crumbs: string[];
  headerExtra?: React.ReactNode;
  settingsHref?: string;
  bare?: boolean;
  children: React.ReactNode;
}) {
  const [open, setOpen] = React.useState(false);
  const pathname = usePathname();
  React.useEffect(() => setOpen(false), [pathname]);

  return (
    <div className="sm-shell sm-print-plain min-h-screen bg-mist desk:grid desk:grid-cols-[252px_minmax(0,1fr)] wide:grid-cols-[280px_minmax(0,1fr)]">
      <aside id="app-sidebar" aria-label="Sidebar" className="sm-rail sm-no-print hidden min-w-0 border-r border-line bg-card desk:block">
        <div className="sticky top-0 h-svh"><Sidebar sections={sections} card={card} footer={footer} collapsible /></div>
      </aside>

      <DialogPrimitive.Root open={open} onOpenChange={setOpen}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-overlay desk:hidden" />
          <DialogPrimitive.Content aria-describedby={undefined}
            className="fixed inset-y-0 left-0 z-50 w-[min(294px,87%)] border-r border-line bg-card shadow-soft desk:hidden">
            <DialogPrimitive.Title className="sr-only">Navigation</DialogPrimitive.Title>
            <DialogPrimitive.Close aria-label="Close navigation" className="absolute right-3 top-6 z-10 rounded-control p-1.5 text-steel hover:bg-hover">
              <X aria-hidden className="size-5" />
            </DialogPrimitive.Close>
            <Sidebar sections={sections} card={card} footer={footer} onNavigate={() => setOpen(false)} />
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>

        <div className="relative min-w-0">
          {bare && (
            <div className="sm-no-print absolute right-6 top-4 z-10 hidden items-center gap-3 desk:flex">
              {headerExtra}
              <AccountMenu me={me} settingsHref={settingsHref} />
            </div>
          )}
          <header className={cn("sm-no-print flex min-h-[64px] items-center gap-3 border-b border-line bg-card px-[4%] py-3 desk:min-h-[74px]", bare && "desk:hidden")}>
            <DialogPrimitive.Trigger asChild>
              <button type="button" aria-label="Open navigation" className="-ml-1.5 rounded-control p-1.5 text-ink hover:bg-hover desk:hidden">
                <Menu aria-hidden className="size-6" />
              </button>
            </DialogPrimitive.Trigger>
            <Link href="/app" aria-label="compeior home" className="desk:hidden">
              <Brand className="h-[26px]" />
            </Link>
            <nav aria-label="Breadcrumb" className="hidden min-w-0 desk:block">
              <ol className="flex items-center gap-2.5 text-[0.91rem] text-steel">
                {crumbs.map((c, i) => (
                  <li key={`${c}-${i}`} className="flex min-w-0 items-center gap-2.5" aria-current={i === crumbs.length - 1 ? "page" : undefined}>
                    {i > 0 && <ChevronRight aria-hidden className="size-3.5 shrink-0" />}
                    <span className={cn("truncate", i === crumbs.length - 1 && "text-ink")}>{c}</span>
                  </li>
                ))}
              </ol>
            </nav>
            <div className="ml-auto flex items-center gap-3">
              {headerExtra}
              <AccountMenu me={me} settingsHref={settingsHref} />
            </div>
          </header>
          <main id="main" tabIndex={-1} className="mx-auto grid w-[min(1100px,92%)] grid-cols-[minmax(0,1fr)] gap-[17px] pb-[66px] pt-[26px] outline-none tablet:gap-[22px]">
            {children}
          </main>
        </div>
      </DialogPrimitive.Root>
    </div>
  );
}
