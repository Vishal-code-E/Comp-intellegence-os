import type { Schemas } from "@/lib/api/client";

export type EventType = Schemas["FeedEvent"]["event_type"];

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

export const EVENT_TONE: Record<EventType, "danger" | "success" | "info" | "warning" | "neutral"> = {
  price_increase: "warning",
  price_decrease: "success",
  plan_added: "info",
  plan_removed: "danger",
  packaging_change: "info",
  feature_change: "neutral",
  trial_change: "neutral",
  release: "neutral",
};

export function confidenceLabel(c: number) {
  const pct = Math.round(c * 100);
  return `${pct}% ${c >= 0.9 ? "high" : c >= 0.7 ? "medium" : "low"} confidence`;
}

export function planName(field_key: string) {
  return field_key.replace(/^plan:/, "").replace(/[:_]/g, " ");
}
