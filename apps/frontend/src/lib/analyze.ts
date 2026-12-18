import type { Schemas } from "./api/client";

export type Analysis = Schemas["AnalysisOut"];

/** Pricing text for "Try a sample": fictional, pasted text never fetches anything. */
export const SAMPLE_INPUT = `Starter
Free
Up to 3 projects

Team
$12 per user / month
14-day free trial

Business
$49 / month
Unlimited projects

Enterprise
Contact sales`;

export const INPUT_KIND_LABEL: Record<Analysis["input_kind"], string> = {
  url: "From the page at",
  name: "From the website for",
  html: "From the pasted HTML",
  text: "From the pasted text",
  invalid: "",
};

/** Statuses that come with plans to show. */
export function hasResults(a: Analysis): boolean {
  return a.plans.length > 0;
}

/** Origin key for matching a competitor's website: lower-case host without
 * "www.", no path, default ports dropped. Null when it isn't a web address. */
export function siteKey(raw: string | null | undefined): string | null {
  if (!raw) return null;
  try {
    const u = new URL(/^https?:\/\//i.test(raw) ? raw : `https://${raw}`);
    return `${u.hostname.toLowerCase().replace(/^www\./, "")}${u.port ? `:${u.port}` : ""}`;
  } catch {
    return null;
  }
}

/** The active competitor whose website is the analyzed page's site, if any. */
export function matchCompetitor(
  competitors: Schemas["CompetitorOut"][], website: string | null | undefined,
): Schemas["CompetitorOut"] | null {
  const key = siteKey(website);
  if (!key) return null;
  return competitors.find((c) => c.status === "active" && siteKey(c.website) === key) ?? null;
}

/** "https://www.acme.com" -> "acme.com", for candidate buttons. */
export function siteLabel(url: string): string {
  return siteKey(url) ?? url;
}
