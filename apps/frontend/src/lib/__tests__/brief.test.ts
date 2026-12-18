import type { Schemas } from "../api/client";
import { buildBrief } from "../brief";

const ev = (id: string, competitor: string, type: Schemas["FeedEvent"]["event_type"], oldAmt: number | null, newAmt: number | null) => ({
  id, competitor_id: competitor, competitor_name: competitor.toUpperCase(), event_type: type, field_key: "pro|month|USD|-|seat",
  old_value: oldAmt === null ? null : { amount_minor: oldAmt, currency: "USD" },
  new_value: newAmt === null ? null : { amount_minor: newAmt, currency: "USD" },
}) as unknown as Schemas["FeedEvent"];

const summary = (over: Partial<Schemas["EventSummary"]>): Schemas["EventSummary"] => ({
  since: "2026-12-11T00:00:00Z", until: "2026-12-18T00:00:00Z", days: 7, total: 0, previous_total: 0,
  by_type: [], by_competitor: [], daily: [], ...over,
});

describe("buildBrief", () => {
  it("says so plainly when nothing changed", () => {
    const b = buildBrief(summary({}), []);
    expect(b.headline).toBe("No confirmed competitor changes in the last 7 days.");
    expect(b.groups).toEqual([]);
  });

  it("summarizes counts, compares windows and ranks the biggest price moves", () => {
    const events = [ev("1", "a", "price_increase", 2500, 3000), ev("2", "b", "price_decrease", 2000, 1000), ev("3", "a", "plan_added", null, 1200)];
    const b = buildBrief(summary({
      total: 3, previous_total: 1,
      by_type: [{ event_type: "price_increase", count: 1 }, { event_type: "price_decrease", count: 1 }, { event_type: "plan_added", count: 1 }],
      by_competitor: [{ competitor_id: "a", competitor_name: "A", count: 2 }, { competitor_id: "b", competitor_name: "B", count: 1 }],
    }), events);
    expect(b.headline).toBe("3 confirmed changes across 2 competitors in the last 7 days, up from 1. Most were 1 price increase and 1 price decrease.");
    expect(b.highlights[0]).toBe("B: Pro plan decreased by 50%.");
    expect(b.highlights).toContain("A: Pro plan added.");
    expect(b.priceChanges).toBe(2);
    expect(b.groups.map((g) => [g.name, g.events.length])).toEqual([["A", 2], ["B", 1]]);
  });
});
