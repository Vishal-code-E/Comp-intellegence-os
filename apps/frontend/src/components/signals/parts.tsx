"use client";
import { Bookmark, BookmarkCheck } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import {
  amountOf, donutGradient, EVENT_LABEL, EVENT_STYLE, EVENT_TYPES, eventTitle, priceText, sparkPoints, tileColor, type EventType, type FeedEvent,
} from "@/lib/events";
import { fmtRelative } from "@/lib/format";
import { useToggleSaved } from "@/lib/queries";
import { cn } from "@/lib/utils";

/** Initial-letter tile. Signalmark never reproduces competitors' logos. */
export function CompanyTile({ name, className }: { name: string; className?: string }) {
  return (
    <span aria-hidden="true" style={{ background: tileColor(name) }}
      className={cn("grid size-[30px] flex-none place-items-center rounded-[9px] text-[1.05rem] font-bold text-white tablet:size-[34px] tablet:text-[1.15rem]", className)}>
      {name.trim().charAt(0).toUpperCase() || "?"}
    </span>
  );
}

export function TypeTag({ type, className }: { type: EventType; className?: string }) {
  return (
    <span className={cn("inline-block whitespace-nowrap rounded-md px-[7px] py-0.5 text-[0.75rem] font-normal tracking-normal", EVENT_STYLE[type].tag, className)}>
      {EVENT_LABEL[type]}
    </span>
  );
}

/** Panel heading row with an optional action on the right. */
export function PanelHead({ title, children, level = 2, id }: { title: string; children?: React.ReactNode; level?: 2 | 3; id?: string }) {
  const H = level === 2 ? "h2" : "h3";
  return (
    <div className="flex items-center justify-between gap-2.5 px-4 pb-3.5 pt-4 tablet:px-[18px]">
      <H id={id} className="text-base font-bold leading-[1.16] tracking-[-0.035em] tablet:text-[1.05rem]">{title}</H>
      {children}
    </div>
  );
}

/** Toggle a change in the member's saved list (aria-pressed, optimistic). */
export function SaveToggle({ orgId, eventId, saved, label, className, withText }: {
  orgId: string; eventId: string; saved: boolean; label: string; className?: string; withText?: boolean;
}) {
  const toggle = useToggleSaved(orgId);
  const Icon = saved ? BookmarkCheck : Bookmark;
  return (
    <button type="button" aria-pressed={saved} disabled={toggle.isPending}
      onClick={() => toggle.mutate({ eventId, save: !saved })}
      className={cn("inline-flex items-center gap-1.5 rounded-lg p-1.5 text-[0.86rem] font-bold hover:bg-mist",
        saved ? "text-cobalt" : "text-steel hover:text-ink", className)}>
      <Icon aria-hidden className={cn("size-[18px]", saved && "fill-cobalt/15")} />
      {withText ? (saved ? "Saved" : "Save") : <span className="sr-only">{saved ? "Saved: " : "Save "}{label}</span>}
    </button>
  );
}

/** One confirmed change: tile, competitor, type, headline and time; links to its evidence. */
/** "$25 → $30" when both sides have an amount. */
export function PriceDelta({ event }: { event: FeedEvent }) {
  if (amountOf(event.old_value) === null && amountOf(event.new_value) === null) return null;
  return (
    <span className="hidden whitespace-nowrap font-bold text-ink phone:inline">
      {priceText(event.old_value, event.field_key)}
      <span aria-hidden> → </span><span className="sr-only"> changed to </span>
      {priceText(event.new_value, event.field_key)}
    </span>
  );
}

export function ChangeRow({ event, href, saved, orgId, withPrice }: {
  event: FeedEvent; href: string; saved?: boolean; orgId?: string; withPrice?: boolean;
}) {
  const title = eventTitle(event);
  return (
    <div className="flex min-w-0 items-center gap-1 border-t border-[#edf0f5] pr-1.5 hover:bg-[#f8faff] tablet:pr-3">
      <Link href={href} className="flex min-w-0 flex-1 items-center gap-2 px-2.5 py-[13px] text-ink hover:no-underline tablet:gap-[11px] tablet:px-[17px] tablet:py-[14px]">
        <CompanyTile name={event.competitor_name} />
        <span className="grid min-w-0 flex-1 gap-[3px]">
          <strong className="flex flex-wrap items-center gap-x-2 gap-y-1 tracking-[-0.02em] [overflow-wrap:anywhere]">
            {event.competitor_name}
            <span className="sr-only"> · </span>
            <TypeTag type={event.event_type} />
            <span className="sr-only"> · </span>
          </strong>
          <span className="text-[0.81rem] font-normal text-[#52617a] tablet:truncate tablet:text-[0.86rem]">{title}</span>
        </span>
        {withPrice && <PriceDelta event={event} />}
        <span className="shrink-0 text-[0.75rem] font-normal text-steel tablet:text-[0.78rem]">
          <span className="sr-only">. Confirmed </span>{fmtRelative(event.confirmed_at)}
        </span>
      </Link>
      {orgId && saved !== undefined && (
        <SaveToggle orgId={orgId} eventId={event.id} saved={saved} label={`${event.competitor_name}: ${title}`} />
      )}
    </div>
  );
}

export function ChangeList({ events, hrefFor, savedIds, orgId, empty, withPrice, label = "Changes", testId }: {
  events: FeedEvent[]; hrefFor: (e: FeedEvent) => string; savedIds?: Set<string>; orgId?: string; empty?: React.ReactNode;
  withPrice?: boolean; label?: string; testId?: string;
}) {
  if (!events.length) return <div className="border-t border-[#edf0f5] px-6 py-[34px] text-center text-steel">{empty ?? "No changes yet."}</div>;
  return (
    <ul aria-label={label} data-testid={testId} className="m-0 list-none p-0">
      {events.map((e) => (
        <li key={e.id}>
          <ChangeRow event={e} href={hrefFor(e)} orgId={orgId} withPrice={withPrice} saved={savedIds ? savedIds.has(e.id) : undefined} />
        </li>
      ))}
    </ul>
  );
}

/** Decorative trend line from real daily counts (aria-hidden; the number is the content). */
export function Sparkline({ values, color }: { values: number[]; color: string }) {
  const id = React.useId();
  const points = sparkPoints(values);
  return (
    <svg aria-hidden="true" focusable="false" viewBox="0 0 100 46" preserveAspectRatio="none"
      className="mt-1 block h-[34px] w-full tablet:absolute tablet:bottom-[13px] tablet:right-2.5 tablet:mt-0 tablet:h-12 tablet:w-[40%] wide:w-[47%]">
      <defs>
        <linearGradient id={id} x2="0" y2="1">
          <stop stopColor={color} stopOpacity=".22" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <polygon points={`0,46 ${points} 100,46`} fill={`url(#${id})`} />
      <polyline points={points} fill="none" stroke={color} strokeWidth="1.9" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export function MetricCard({ icon: Icon, label, value, caption, trend, color }: {
  icon: React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>; label: string; value: number | string; caption: string;
  trend?: number[]; color: string;
}) {
  return (
    <section className="relative min-w-0 overflow-hidden rounded-[10px] border border-line bg-white px-2 pb-[5px] pt-2.5 tablet:rounded-[14px] tablet:p-[13px] wide:px-4 wide:pb-[11px] wide:pt-[17px]">
      <h2 className="flex min-h-[34px] items-center gap-[7px] text-[0.75rem] font-normal leading-[1.2] text-[#53627b] tablet:min-h-0 tablet:text-[0.83rem] tablet:leading-normal desk:text-[0.88rem]">
        <Icon aria-hidden className="hidden size-4 tablet:block" />
        {label}
      </h2>
      <p className="my-0.5 text-[1.7rem] font-bold leading-[1.25] tracking-[-0.055em] text-ink tablet:mb-[3px] tablet:mt-1.5 tablet:text-[2.1rem]">{value}</p>
      <p className="hidden text-[0.78rem] text-steel tablet:block">{caption}</p>
      {trend && <Sparkline values={trend} color={color} />}
    </section>
  );
}

/** Donut and legend of changes by type. Legend entries link to the filtered feed. */
export function Breakdown({ counts, feedHref, title = "Change breakdown" }: {
  counts: Partial<Record<EventType, number>>; feedHref?: (type: EventType) => string; title?: string;
}) {
  const shown = EVENT_TYPES.filter((t) => (counts[t] ?? 0) > 0);
  const total = shown.reduce((n, t) => n + (counts[t] ?? 0), 0);
  const parts = shown.map((t) => ({ color: EVENT_STYLE[t].color, count: counts[t] ?? 0 }));
  return (
    <section aria-labelledby="breakdown-title" className="min-w-0 rounded-[14px] border border-line bg-white pb-3">
      <PanelHead id="breakdown-title" title={title} />
      <div role="img" aria-label={total ? `${total} changes: ${shown.map((t) => `${counts[t]} ${EVENT_LABEL[t].toLowerCase()}`).join(", ")}` : "No changes in this period"}
        className="mx-auto mb-4 mt-2.5 grid aspect-square w-[136px] place-items-center rounded-full"
        style={{ background: donutGradient(parts) }}>
        <span className="grid aspect-square w-[103px] content-center justify-items-center rounded-full bg-white">
          <b className="text-[1.7rem] leading-[1.2]">{total}</b>
          <small className="text-[0.78rem] text-steel">{total === 1 ? "Change" : "Changes"}</small>
        </span>
      </div>
      {shown.length === 0 ? (
        <p className="px-[19px] text-center text-[0.88rem] text-steel">Confirmed changes will be grouped here.</p>
      ) : (
        <ul className="m-0 grid list-none gap-2 px-[19px] py-0">
          {shown.map((t) => {
            const body = (
              <>
                <i aria-hidden="true" className="size-[9px] shrink-0 rounded-[3px]" style={{ background: EVENT_STYLE[t].color }} />
                {EVENT_LABEL[t]}
                <span className="sr-only">: </span>
                <b className="ml-auto text-ink">{counts[t]}</b>
              </>
            );
            return (
              <li key={t}>
                {feedHref ? (
                  <Link href={feedHref(t)} className="flex items-center gap-2 font-normal text-[#475575] hover:text-cobalt">
                    {body}<span className="sr-only">. Show in change feed</span>
                  </Link>
                ) : <span className="flex items-center gap-2 text-[#475575]">{body}</span>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
