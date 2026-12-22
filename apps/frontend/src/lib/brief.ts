import type { Schemas } from "./api/client";
import { EVENT_LABEL, eventTitle, percentChange, type EventType, type FeedEvent } from "./events";

export type Brief = {
  headline: string;
  highlights: string[];
  counts: Partial<Record<EventType, number>>;
  priceChanges: number;
  groups: { competitorId: string; name: string; events: FeedEvent[] }[];
};

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** Assemble the weekly brief from the server summary and the window's
 * events. Pure: no invented data, every line comes from a confirmed event. */
export function buildBrief(summary: Schemas["EventSummary"], events: FeedEvent[]): Brief {
  const counts = Object.fromEntries(summary.by_type.map((t) => [t.event_type, t.count])) as Partial<Record<EventType, number>>;
  const priceChanges = (counts.price_increase ?? 0) + (counts.price_decrease ?? 0);

  const byCompetitor = new Map<string, { competitorId: string; name: string; events: FeedEvent[] }>();
  for (const e of events) {
    const g = byCompetitor.get(e.competitor_id) ?? { competitorId: e.competitor_id, name: e.competitor_name, events: [] };
    g.events.push(e);
    byCompetitor.set(e.competitor_id, g);
  }
  const groups = [...byCompetitor.values()].sort((a, b) => b.events.length - a.events.length || a.name.localeCompare(b.name));

  if (summary.total === 0) {
    return { headline: `No confirmed competitor changes in the last ${summary.days} days.`, highlights: [], counts, priceChanges, groups };
  }

  const top = summary.by_type.slice(0, 2).map((t) => `${plural(t.count, EVENT_LABEL[t.event_type].toLowerCase())}`);
  const compared = summary.previous_total === 0 ? "" :
    summary.total > summary.previous_total ? `, up from ${summary.previous_total}` :
    summary.total < summary.previous_total ? `, down from ${summary.previous_total}` : ", the same as the period before";
  const headline = `${plural(summary.total, "confirmed change")} across ${plural(summary.by_competitor.length, "competitor")} in the last ${summary.days} days${compared}. Most were ${top.join(" and ")}.`;

  // Largest price moves first, then plan launches and removals, then releases and product changes.
  const moves = events
    .filter((e) => e.event_type === "price_increase" || e.event_type === "price_decrease")
    .map((e) => ({ e, pct: Math.abs(percentChange(e.old_value, e.new_value) ?? 0) }))
    .sort((a, b) => b.pct - a.pct)
    .slice(0, 3)
    .map(({ e }) => `${e.competitor_name}: ${eventTitle(e)}.`);
  const plans = events
    .filter((e) => e.event_type === "plan_added" || e.event_type === "plan_removed")
    .slice(0, 2)
    .map((e) => `${e.competitor_name}: ${eventTitle(e)}.`);

  const product = events
    .filter((e) => e.event_type === "release" || e.event_type === "feature_change")
    .slice(0, 3)
    .map((e) => `${e.competitor_name}: ${eventTitle(e)}.`);

  return { headline, highlights: [...moves, ...plans, ...product].slice(0, 6), counts, priceChanges, groups };
}
