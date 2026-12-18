/**
 * Public plan list for the marketing site. Mirrors the plans seeded by
 * migration 0001/0003 (GET /v1/plans needs a session, so the public page
 * can't read it). The signed-in app always reads plans and effective
 * limits from the API; if the seed changes, update this list with it.
 */
export type PlanCode = "starter" | "growth" | "business" | "agency";

export interface Plan {
  code: PlanCode;
  name: string;
  priceUsd: number;
  seats: number;
  competitors: number;
  pages: number;
  checksPerCycle: number;
  minIntervalHours: number;
  history: string;
  weeklyDigest: boolean;
  csvExport: boolean;
  whiteLabel: boolean;
}

export const PLANS: readonly Plan[] = [
  { code: "starter", name: "Starter", priceUsd: 19, seats: 1, competitors: 3, pages: 15, checksPerCycle: 450, minIntervalHours: 24, history: "90 days", weeklyDigest: true, csvExport: false, whiteLabel: false },
  { code: "growth", name: "Growth", priceUsd: 49, seats: 5, competitors: 10, pages: 50, checksPerCycle: 3000, minIntervalHours: 6, history: "1 year", weeklyDigest: true, csvExport: true, whiteLabel: false },
  { code: "business", name: "Business", priceUsd: 99, seats: 15, competitors: 25, pages: 150, checksPerCycle: 9000, minIntervalHours: 6, history: "2 years", weeklyDigest: true, csvExport: true, whiteLabel: false },
  { code: "agency", name: "Agency", priceUsd: 199, seats: 30, competitors: 50, pages: 300, checksPerCycle: 18000, minIntervalHours: 6, history: "2 years", weeklyDigest: true, csvExport: true, whiteLabel: true },
];

/** The plan the marketing page highlights. */
export const FEATURED_PLAN: PlanCode = "growth";

/** Add-on hypotheses. Page slots do not include extra checks. */
export const ADDONS = [
  { code: "extra_seat", label: "Extra seat", priceUsd: 3 },
  { code: "page_slots_25", label: "25 page slots", priceUsd: 9 },
  { code: "checks_1000", label: "1,000 standard checks", priceUsd: 5 },
] as const;

export function planByCode(code: PlanCode): Plan {
  const plan = PLANS.find((p) => p.code === code);
  if (!plan) throw new Error(`Unknown plan: ${code}`);
  return plan;
}

export function isPlanCode(value: unknown): value is PlanCode {
  return typeof value === "string" && PLANS.some((p) => p.code === value);
}

/**
 * Logical checks needed in one billing cycle: one per page per scheduled run.
 * A shared fetch serves every teammate, so seats never multiply checks.
 * e.g. 50 pages every 6 hours over 30 days = 50 × 120 = 6,000.
 */
export function projectedChecks(pages: number, intervalHours: number, cycleDays: number): number {
  if (pages <= 0 || intervalHours <= 0 || cycleDays <= 0) return 0;
  return pages * Math.ceil((cycleDays * 24) / intervalHours);
}

export type Capacity = { used: number; limit: number; over: number };

export function capacity(used: number, limit: number): Capacity {
  return { used, limit, over: Math.max(0, used - limit) };
}

export function formatCount(n: number): string {
  return n.toLocaleString("en-US");
}
