import type { Schemas } from "./api/client";

export type Candidate = Schemas["DiscoveryCandidate"];

export const PAGE_TYPE_LABEL: Record<Candidate["page_type"], string> = {
  pricing: "Pricing",
  product: "Product",
  changelog: "Release notes",
};
const TYPE_ORDER: Candidate["page_type"][] = ["pricing", "product", "changelog"];

/** Comparable form of a URL: lower-case host, no fragment, no trailing slash. */
export function comparableUrl(url: string): string {
  try {
    const u = new URL(url);
    u.hash = "";
    const path = u.pathname.replace(/\/+$/, "") || "/";
    return `${u.protocol}//${u.host.toLowerCase()}${path}${u.search}`;
  } catch {
    return url.trim().replace(/\/+$/, "").toLowerCase();
  }
}

/** Discovery scores add up link signals (navigation 50, sitemap 35,
 * homepage 30, common path 20, matching heading +20). */
export function relevance(score: number): "High" | "Medium" | "Low" {
  return score >= 70 ? "High" : score >= 40 ? "Medium" : "Low";
}

export function reasonText(reason: string): string {
  const parts = reason.split(",").map((p) => p.trim()).filter(Boolean);
  const text = parts.join(" · ");
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "Suggested by discovery";
}

export type CandidateState = "selectable" | "watched";

/** Deduplicate by comparable URL (keeping the best score) and mark each
 * candidate selectable or already watched. One address can be watched once
 * per page type. */
export function prepareCandidates(candidates: Candidate[], watches: Pick<Candidate, "url" | "page_type">[]) {
  const keyOf = (c: Pick<Candidate, "url" | "page_type">) => `${comparableUrl(c.url)}|${c.page_type}`;
  const watched = new Set(watches.map(keyOf));
  const best = new Map<string, Candidate>();
  for (const c of candidates) {
    const key = keyOf(c);
    const prev = best.get(key);
    if (!prev || prev.score < c.score) best.set(key, c);
  }
  return [...best.values()]
    .sort((a, b) => TYPE_ORDER.indexOf(a.page_type) - TYPE_ORDER.indexOf(b.page_type) || b.score - a.score || a.url.localeCompare(b.url))
    .map((c) => ({
      ...c,
      key: keyOf(c),
      state: (watched.has(keyOf(c)) ? "watched" : "selectable") as CandidateState,
    }));
}

/** Logical checks per 30-day cycle for pages on one interval (a rough local
 * figure; the server projection is authoritative). */
export function roughChecks(pages: number, intervalSeconds: number, days = 30) {
  return pages * Math.ceil((days * 86_400) / intervalSeconds);
}
