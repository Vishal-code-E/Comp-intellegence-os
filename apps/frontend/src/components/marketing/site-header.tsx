"use client";
import Link from "next/link";
import * as React from "react";
import { Brand, Icon } from "@/components/brand/icon";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const ANCHORS = [
  { href: "/#how", label: "How it works" },
  { href: "/#use", label: "Use cases" },
  { href: "/#pricing", label: "Pricing" },
  { href: "/#faq", label: "FAQ" },
  { href: "/contact", label: "Contact" },
];

export function SiteHeader() {
  const [open, setOpen] = React.useState(false);
  const navId = React.useId();
  React.useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <header className="relative z-[4] mx-auto flex h-[70px] w-[min(var(--page),89%)] items-center justify-between tablet:h-[86px]">
      <Link href="/" aria-label="Signalmark home" className="flex rounded-sm">
        <Brand className="gap-1.5 text-[1.1rem] tracking-[-0.065em] tiny:text-[1.22rem] tablet:gap-[9px] tablet:text-[1.48rem] tablet:tracking-[-0.06em]"
          markClassName="size-[29px] tablet:size-[35px]" />
      </Link>
      <nav id={navId} aria-label="Main"
        className={cn(
          "text-[0.94rem]",
          open
            ? "absolute inset-x-0 top-16 grid gap-[15px] rounded-xl bg-white p-4 text-ink shadow-soft"
            : "hidden tablet:flex tablet:items-center tablet:gap-[18px] desk:ml-11 desk:gap-[30px]",
        )}>
        {ANCHORS.map((a) => (
          <a key={a.href} href={a.href} onClick={() => setOpen(false)} className="rounded-sm hover:text-[#a9ccff] max-tablet:hover:text-cobalt">{a.label}</a>
        ))}
        <Link href="/login" className="rounded-sm hover:text-cobalt tablet:hidden">Sign in</Link>
      </nav>
      <div className="flex items-center gap-[7px] text-[0.94rem] tiny:gap-[15px] tablet:gap-[22px]">
        <Link href="/login" className="hidden rounded-sm hover:text-[#a9ccff] desk:inline">Sign in</Link>
        <Button asChild variant="white" className="min-h-9 px-[13px] text-[0.84rem] tablet:min-h-10 tablet:px-[17px] tablet:text-[0.9rem]">
          <Link href="/register">Start free trial</Link>
        </Button>
        <button type="button" className="flex rounded-sm p-1 tablet:hidden" aria-label="Navigation menu" aria-expanded={open} aria-controls={navId}
          onClick={() => setOpen((v) => !v)}>
          <Icon name="menu" className="size-[22px]" />
        </button>
      </div>
    </header>
  );
}
