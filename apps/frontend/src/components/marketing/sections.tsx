"use client";
import Link from "next/link";
import * as React from "react";
import { Brand } from "@/components/brand/icon";
import { Button } from "@/components/ui/button";
import { FEATURED_PLAN, PLANS, formatCount } from "@/lib/plans";
import { cn } from "@/lib/utils";
import { EvidenceIllustration } from "./product-preview";

const HERO_BTN = "min-h-[46px] px-2.5 text-[0.86rem] tiny:px-[13px] tiny:text-[0.92rem] phone:px-4 tablet:min-h-[49px] tablet:px-[22px] tablet:text-base";

export function HeroActions() {
  return (
    <div className="flex flex-wrap justify-center gap-[9px] tiny:flex-nowrap tablet:gap-3">
      <Button size="hero" variant="white" asChild className={HERO_BTN}><Link href="/register">Start free trial</Link></Button>
      <Button size="hero" variant="glass" asChild className={HERO_BTN}><a href="#how">See how it works</a></Button>
    </div>
  );
}

const USE_CASES = [
  { audience: "Founders", copy: "Check whether a competitor’s new price changes how your plan compares." },
  { audience: "Product teams", copy: "See when a feature moves to a different plan." },
  { audience: "Marketing teams", copy: "Know when a trial or offer changes before your next campaign." },
];

export function UseCases() {
  const [active, setActive] = React.useState(0);
  return (
    <div className="mt-7 tablet:mt-12 tablet:grid tablet:grid-cols-[38%_58%] tablet:items-center tablet:gap-[4%] desk:grid-cols-[40%_1fr] desk:gap-[7%]">
      <div role="tablist" aria-label="Use cases" aria-orientation="vertical"
        onKeyDown={(e) => {
          if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
          e.preventDefault();
          const next = (active + (e.key === "ArrowDown" ? 1 : USE_CASES.length - 1)) % USE_CASES.length;
          setActive(next);
          document.getElementById(`use-tab-${next}`)?.focus();
        }}>
        {USE_CASES.map((u, i) => (
          <button key={u.audience} id={`use-tab-${i}`} type="button" role="tab" aria-selected={i === active} aria-controls="use-panel"
            tabIndex={i === active ? 0 : -1} onClick={() => setActive(i)}
            className={cn("w-full border-l-2 p-4 text-left text-[1.24rem] tablet:p-[23px]",
              i === active ? "border-cobalt bg-mist text-ink" : "border-line text-steel")}>
            {u.audience}
            {i === active && <p className="mt-2 text-base text-steel">{u.copy}</p>}
          </button>
        ))}
      </div>
      <div id="use-panel" role="tabpanel" aria-labelledby={`use-tab-${active}`}
        className="mt-6 rounded-panel border border-line bg-white p-4 shadow-soft tablet:mt-0 tablet:p-6">
        <EvidenceIllustration variant={active} />
      </div>
    </div>
  );
}

export function PlanCards() {
  return (
    <div className="my-8 mb-[22px] grid grid-cols-1 gap-3.5 phone:grid-cols-2 desk:grid-cols-4">
      {PLANS.map((p) => {
        const featured = p.code === FEATURED_PLAN;
        return (
          <div key={p.code} className={cn("rounded-2xl border border-line p-6 phone:max-tablet:text-[0.9rem] tablet:p-6 desk:p-[17px] wide:p-6", featured && "border-navy bg-navy text-white")}>
            <h3 className="text-[1.3rem] font-bold leading-[1.16] tracking-[-0.04em]">{p.name}</h3>
            <div>
              <strong className="text-[2rem] tracking-[-0.055em] tablet:text-[2.6rem]">${p.priceUsd}</strong> / mo
            </div>
            <ul className="mb-[26px] mt-[15px] list-none p-0 leading-[2]">
              <li>{p.seats} seat{p.seats > 1 ? "s" : ""}</li>
              <li>{p.competitors} competitors</li>
              <li>{p.pages} pages</li>
              <li>{formatCount(p.checksPerCycle)} checks per cycle</li>
              <li>Checks as often as every {p.minIntervalHours === 24 ? "day" : `${p.minIntervalHours} hours`}</li>
            </ul>
            <Button size="hero" variant={featured ? "white" : "lift"} asChild
              className={cn("w-full px-[9px] text-[0.9rem]", featured ? "min-h-9 tablet:min-h-10 tablet:text-[0.9rem]" : "tablet:text-base")}>
              <Link href={`/register?plan=${p.code}`} aria-label={`Start with ${p.name}`}>Start with {p.name}</Link>
            </Button>
          </div>
        );
      })}
    </div>
  );
}

const FOOTER = [
  { title: "Product", links: [["How it works", "/#how"], ["Use cases", "/#use"], ["Pricing", "/#pricing"]] },
  { title: "Workspace", links: [["Sign in", "/login"], ["Create account", "/register"], ["Your workspaces", "/app"]] },
  { title: "Support", links: [["Contact us", "/contact"], ["Questions", "/#faq"]] },
  { title: "Legal", links: [["Terms", "/terms"], ["Privacy", "/privacy"], ["Refunds", "/refunds"]] },
] as const;

export function SiteFooter() {
  return (
    <footer className="bg-navy pb-9 pt-14 text-white">
      <div className="mx-auto grid w-[min(var(--page),89%)] gap-10 desk:grid-cols-[minmax(0,1.2fr)_repeat(4,minmax(0,1fr))]">
        <div>
          <Link href="/" aria-label="compeior home" className="inline-flex"><Brand tone="dark" className="h-[34px]" /></Link>
          <p className="mt-4 max-w-[280px] text-white/75">Follow pricing changes and check the evidence behind them.</p>
        </div>
        {FOOTER.map((col) => (
          <nav key={col.title} aria-label={col.title}>
            <p className="font-bold">{col.title}</p>
            <ul className="mt-4 grid gap-3 text-white/75">
              {col.links.map(([label, href]) => <li key={label}><Link href={href} className="hover:text-white">{label}</Link></li>)}
            </ul>
          </nav>
        ))}
      </div>
      <div className="mx-auto mt-12 flex w-[min(var(--page),89%)] flex-wrap justify-between gap-3 border-t border-white/15 pt-7 text-white/70">
        <span>© {new Date().getFullYear()} compeior</span>
        <span>Public pages only. We respect robots.txt and never bypass blocking.</span>
      </div>
    </footer>
  );
}
