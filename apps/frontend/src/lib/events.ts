import type { Schemas } from "./api/client";
import { fmtMoneyMinor } from "./format";

export type EventType = Schemas["FeedEvent"]["event_type"];
export type FeedEvent = Schemas["FeedEvent"];
type Value = Record<string, unknown> | null | undefined;

export const EVENT_TYPES: EventType[] = [
  "price_increase", "price_decrease", "plan_added", "plan_removed",
  "packaging_change", "trial_change", "feature_change", "release",
];

export const EVENT_LABEL: Record<EventType, string> = {
  price_increase: "Price increase",
  price_decrease: "Price decrease",
  plan_added: "Plan added",
  plan_removed: "Plan removed",
  packaging_change: "Packaging change",
  feature_change: "Feature change",
  trial_change: "Trial change",
  release: "Release",
};

/** Chart colour and tag tint per type. Text is always shown with colour. */
export const EVENT_STYLE: Record<EventType, { color: string; tag: string }> = {
  price_increase: { color: "#3267ed", tag: "bg-[#e9efff] text-[#2551c2]" },
  price_decrease: { color: "#16ab92", tag: "bg-[#dff7ef] text-[#10725e]" },
  plan_added: { color: "#8d65e7", tag: "bg-[#f1eaff] text-[#6c3db2]" },
  plan_removed: { color: "#d2557a", tag: "bg-[#ffebef] text-[#a23047]" },
  packaging_change: { color: "#e0a13a", tag: "bg-[#fff2da] text-[#8b4f02]" },
  trial_change: { color: "#2a9fd6", tag: "bg-[#e3f4fd] text-[#145f84]" },
  feature_change: { color: "#7d8aa3", tag: "bg-[#eef1f6] text-[#465670]" },
  release: { color: "#5b6ee1", tag: "bg-[#eceefe] text-[#3a47a8]" },
};

const PERIOD: Record<string, string> = {
  month: "month", monthly: "month", year: "year", annual: "year", yearly: "year", week: "week", day: "day",
};
const UNIT: Record<string, string> = {
  seat: "user", user: "user", member: "user", workspace: "workspace", flat: "", account: "account",
};

/** Field keys are ``plan|period|currency|region|unit`` (see the pricing extractor). */
export function parseFieldKey(fieldKey: string) {
  const [plan = "", period = "", currency = "", region = "", unit = ""] = fieldKey.split("|");
  const clean = (v: string) => (v === "-" ? "" : v);
  return { plan: clean(plan), period: clean(period), currency: clean(currency), region: clean(region), unit: clean(unit) };
}

export function titleCase(slug: string) {
  const words = slug.replace(/[-_]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "";
}

export function planName(fieldKey: string, fallback?: string | null) {
  return fallback || titleCase(parseFieldKey(fieldKey).plan) || "Plan";
}

/** "per user / month", "per month", or "" when unknown. */
export function billingUnit(fieldKey: string, value?: Value) {
  const parts = parseFieldKey(fieldKey);
  const period = PERIOD[String(value?.billing_period ?? parts.period)] ?? "";
  const unitKey = String(value?.pricing_unit ?? parts.unit);
  const unit = unitKey in UNIT ? UNIT[unitKey] : unitKey && unitKey !== "unknown" ? unitKey : "";
  if (unit && period) return `per ${unit} / ${period}`;
  if (period) return `per ${period}`;
  return unit ? `per ${unit}` : "";
}

export function amountOf(value: Value): number | null {
  const n = value?.amount_minor;
  return typeof n === "number" ? n : null;
}

/** Display a normalized price value: "$30", "Free", "Contact sales" or "—". */
export function priceText(value: Value, fieldKey = ""): string {
  if (!value) return "—";
  const kind = value.price_kind as string | undefined;
  const amount = amountOf(value);
  if (amount === null) {
    if (kind === "free") return "Free";
    if (kind === "contact") return "Contact sales";
    return kind && kind !== "amount" ? titleCase(kind) : "—";
  }
  const currency = (value.currency as string | null) || parseFieldKey(fieldKey).currency || "USD";
  const text = fmtMoneyMinor(amount, currency);
  return text.endsWith(".00") ? text.slice(0, -3) : text;
}

export function percentChange(oldValue: Value, newValue: Value): number | null {
  const a = amountOf(oldValue);
  const b = amountOf(newValue);
  if (a === null || b === null || a === 0) return null;
  return Math.round(((b - a) / a) * 100);
}

const text = (v: unknown) => (typeof v === "string" ? v : "");

/** What a release or product-page event is about, or null for pricing events.
 * ``item`` is the entry or section title; "page" is a whole-page rework. */
export function pageItem(e: Pick<FeedEvent, "old_value" | "new_value">): { kind: "release" | "section" | "page"; item: string } | null {
  const value = e.new_value ?? e.old_value;
  const kind = value?.kind;
  return kind === "release" || kind === "section" || kind === "page" ? { kind, item: text(value?.title) } : null;
}

/** The text shown for one side of a release or product-page event. */
export function pageItemText(value: Value): { title: string; detail: string } | null {
  if (!value) return null;
  if (value.kind === "page") {
    const n = Number(value.sections ?? 0);
    const names = (key: string) => (Array.isArray(value[key]) ? (value[key] as unknown[]).map(text).filter(Boolean).join(", ") : "");
    const detail = names("added") ? `New: ${names("added")}` : names("removed") ? `No longer there: ${names("removed")}` : "";
    return { title: `${n} section${n === 1 ? "" : "s"}`, detail };
  }
  return { title: text(value.title), detail: text(value.summary) || (text(value.date) && `Dated ${text(value.date)}`) };
}

/** One-line headline for an event, e.g. "Pro plan increased by 20%". */
export function eventTitle(e: Pick<FeedEvent, "event_type" | "field_key" | "old_value" | "new_value">, plan?: string | null): string {
  const page = pageItem(e);
  if (page?.kind === "release") return `Released: ${page.item}`;
  if (page?.kind === "page") return "Product page reworked";
  if (page) return `${!e.old_value ? "Added" : !e.new_value ? "Removed" : "Updated"}: ${page.item}`;
  const name = planName(e.field_key, plan);
  const pct = percentChange(e.old_value, e.new_value);
  switch (e.event_type) {
    case "price_increase":
      return pct !== null ? `${name} plan increased by ${Math.abs(pct)}%` : `${name} plan price increased`;
    case "price_decrease":
      return pct !== null ? `${name} plan decreased by ${Math.abs(pct)}%` : `${name} plan price decreased`;
    case "plan_added":
      return `${name} plan added`;
    case "plan_removed":
      return `${name} plan removed`;
    case "trial_change": {
      const before = e.old_value?.trial_days;
      const after = e.new_value?.trial_days;
      return before != null && after != null ? `${name} trial changed from ${before} to ${after} days` : `${name} trial changed`;
    }
    default:
      return `${name}: ${EVENT_LABEL[e.event_type].toLowerCase()}`;
  }
}

export function confidenceLabel(c: number) {
  const pct = Math.round(c * 100);
  return `${pct}% ${c >= 0.9 ? "high" : c >= 0.7 ? "medium" : "low"} confidence`;
}

export function hostOf(url: string) {
  try {
    const u = new URL(url);
    return `${u.host}${u.pathname === "/" ? "" : u.pathname}`;
  } catch {
    return url;
  }
}

const TILE_COLORS = ["#2358df", "#7846cf", "#087d69", "#c2531f", "#1d6fa5", "#a23d79", "#4f5b70", "#0f766e"];

/** Stable tile colour for a competitor (initial-letter tiles, never logos). */
export function tileColor(seed: string) {
  let h = 0;
  for (let i = 0; i < seed.length; i++) h = (h * 31 + seed.charCodeAt(i)) >>> 0;
  return TILE_COLORS[h % TILE_COLORS.length];
}

/** Conic-gradient stops for a donut of counts. */
export function donutGradient(parts: { color: string; count: number }[]) {
  const total = parts.reduce((n, p) => n + p.count, 0);
  if (!total) return "conic-gradient(var(--line) 0 100%)";
  let at = 0;
  const stops = parts.filter((p) => p.count > 0).map((p) => {
    const from = at;
    at += (p.count / total) * 100;
    return `${p.color} ${from.toFixed(2)}% ${at.toFixed(2)}%`;
  });
  return `conic-gradient(${stops.join(", ")})`;
}

/** Sparkline points (100×46 box) for a series of counts. */
export function sparkPoints(values: number[]) {
  if (values.length < 2) return "0,40 100,40";
  const max = Math.max(1, ...values);
  return values
    .map((v, i) => `${((i / (values.length - 1)) * 100).toFixed(1)},${(42 - (v / max) * 34).toFixed(1)}`)
    .join(" ");
}
