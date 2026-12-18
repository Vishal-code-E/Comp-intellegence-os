"use client";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { ChevronRight, LogOut, Menu, Settings, ShieldCheck, UserRound, X, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { useLogout } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { Brand } from "../brand/icon";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "../ui/dropdown-menu";

export type NavItem = { href: string; label: string; icon: LucideIcon; exact?: boolean };
export type NavSection = { title: string; items: NavItem[] };

function isActive(pathname: string, item: NavItem) {
  return item.exact ? pathname === item.href : pathname === item.href || pathname.startsWith(`${item.href}/`);
}

function NavLinks({ sections, onNavigate }: { sections: NavSection[]; onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <>
      {sections.map((section) => (
        <nav key={section.title} aria-label={section.title} className="grid gap-1">
          <p className="mx-3 mb-1.5 text-[0.75rem] tracking-[0.09em] text-steel">{section.title.toUpperCase()}</p>
          {section.items.map((item) => {
            const active = isActive(pathname, item);
            const Icon = item.icon;
            return (
              <Link key={item.href} href={item.href} onClick={onNavigate} aria-current={active ? "page" : undefined}
                className={cn("flex items-center gap-[13px] rounded-[9px] px-3.5 py-2.5 text-[0.94rem] hover:no-underline",
                  active ? "bg-[#e9efff] font-bold text-cobalt" : "text-[#465670] hover:bg-mist")}>
                <Icon aria-hidden className="size-[19px] shrink-0" />
                {item.label}
              </Link>
            );
          })}
        </nav>
      ))}
    </>
  );
}

function Sidebar({ sections, card, footer, onNavigate }: {
  sections: NavSection[]; card?: React.ReactNode; footer?: React.ReactNode; onNavigate?: () => void;
}) {
  return (
    <div className="flex h-full flex-col gap-[25px] overflow-y-auto px-4 py-[27px] max-wide:px-2.5 max-wide:py-5">
      <Link href="/app" aria-label="Signalmark home" className="px-2.5" onClick={onNavigate}>
        <Brand className="gap-2 text-[1.3rem]" markClassName="size-[30px] text-cobalt" />
      </Link>
      {card}
      <div className="grid gap-[18px]">
        <NavLinks sections={sections} onNavigate={onNavigate} />
      </div>
      {footer && <div className="mt-auto grid gap-1 border-t border-line pt-[18px]">{footer}</div>}
    </div>
  );
}

/** A quiet bottom-of-sidebar link or button. */
export function SidebarAction({ href, onClick, icon: Icon, children }: {
  href?: string; onClick?: () => void; icon: LucideIcon; children: React.ReactNode;
}) {
  const cls = "flex w-full items-center gap-[13px] rounded-[9px] px-3.5 py-2.5 text-left text-[0.94rem] text-[#465670] hover:bg-mist hover:no-underline";
  return href
    ? <Link href={href} className={cls}><Icon aria-hidden className="size-[19px]" />{children}</Link>
    : <button type="button" onClick={onClick} className={cls}><Icon aria-hidden className="size-[19px]" />{children}</button>;
}

export function AccountMenu({ me, settingsHref }: { me: Schemas["MeOut"]; settingsHref?: string }) {
  const router = useRouter();
  const logout = useLogout();
  const initials = (me.display_name || me.email).slice(0, 1).toUpperCase();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" aria-label={`Account menu for ${me.email}`}
          className="grid size-10 place-items-center rounded-full border border-line bg-white text-[0.95rem] font-bold text-cobalt hover:bg-mist">
          {initials}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuLabel>{me.display_name ? `${me.display_name} · ${me.email}` : me.email}</DropdownMenuLabel>
        {settingsHref && <DropdownMenuItem onSelect={() => router.push(settingsHref)}><Settings aria-hidden /> Settings</DropdownMenuItem>}
        {me.is_staff && <DropdownMenuItem onSelect={() => router.push("/admin")}><ShieldCheck aria-hidden /> Operator console</DropdownMenuItem>}
        <DropdownMenuItem onSelect={() => router.push("/app")}><UserRound aria-hidden /> All workspaces</DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => logout.mutate(undefined, { onSettled: () => window.location.assign("/login") })}>
          <LogOut aria-hidden /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/**
 * Signed-in layout from the design handoff: a sticky 238px sidebar on desktop
 * that becomes a modal drawer below 980px (focus trapped, Escape closes,
 * focus returns to the menu button), a breadcrumb header and a centred main
 * column. Authorization is never decided here: the API checks every request.
 */
export function AppShell({ me, sections, card, footer, crumbs, headerExtra, settingsHref, children }: {
  me: Schemas["MeOut"];
  sections: NavSection[];
  card?: React.ReactNode;
  footer?: React.ReactNode;
  crumbs: string[];
  headerExtra?: React.ReactNode;
  settingsHref?: string;
  children: React.ReactNode;
}) {
  const [open, setOpen] = React.useState(false);
  const pathname = usePathname();
  React.useEffect(() => setOpen(false), [pathname]);

  return (
    <div className="sm-print-plain min-h-screen bg-mist desk:grid desk:grid-cols-[205px_minmax(0,1fr)] wide:grid-cols-[238px_minmax(0,1fr)]">
      <aside aria-label="Sidebar" className="sm-no-print hidden border-r border-line bg-white desk:block">
        <div className="sticky top-0 h-svh"><Sidebar sections={sections} card={card} footer={footer} /></div>
      </aside>

      <DialogPrimitive.Root open={open} onOpenChange={setOpen}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-[#07193378] desk:hidden" />
          <DialogPrimitive.Content aria-describedby={undefined}
            className="fixed inset-y-0 left-0 z-50 w-[min(285px,87%)] border-r border-line bg-white shadow-soft desk:hidden">
            <DialogPrimitive.Title className="sr-only">Navigation</DialogPrimitive.Title>
            <DialogPrimitive.Close aria-label="Close navigation" className="absolute right-3 top-6 rounded-md p-1.5 text-steel hover:bg-mist">
              <X aria-hidden className="size-5" />
            </DialogPrimitive.Close>
            <Sidebar sections={sections} card={card} footer={footer} onNavigate={() => setOpen(false)} />
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>

        <div className="min-w-0">
          <header className="sm-no-print flex min-h-[64px] items-center gap-3 border-b border-line bg-white px-[4%] py-3 desk:min-h-[74px]">
            <DialogPrimitive.Trigger asChild>
              <button type="button" aria-label="Open navigation" className="-ml-1.5 rounded-md p-1.5 text-ink hover:bg-mist desk:hidden">
                <Menu aria-hidden className="size-6" />
              </button>
            </DialogPrimitive.Trigger>
            <Link href="/app" aria-label="Signalmark home" className="desk:hidden">
              <Brand className="gap-1.5 text-[1.19rem]" markClassName="size-[27px] text-cobalt" />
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
