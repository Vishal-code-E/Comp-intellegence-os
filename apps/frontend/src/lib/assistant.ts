import type { Schemas } from "./api/client";
import type { Analysis } from "./analyze";

export type Turn = Schemas["AssistantTurn"];

/** One entry in the Assistant conversation (route: /orgs/{id}/analyze). */
export type Entry =
  | { id: string; kind: "user"; text: string }
  | { id: string; kind: "reply"; text: string; analyses: Analysis[] }
  | { id: string; kind: "analysis"; analysis: Analysis; typedName: string | null; input: string }
  | { id: string; kind: "error"; error: unknown; retry: () => void };

const URL_RE = /^(https?:\/\/\S+|(?:[a-z0-9-]+\.)+[a-z]{2,}(?:\/\S*)?)$/i;
const HTML_RE = /<\/?[a-z][\s\S]*>/i;

/**
 * Where a message goes. Links and pasted pricing (several lines, or HTML)
 * go straight to the deterministic analyzer: it is free and instant. Other
 * single lines are questions (or names) for the assistant when it is on;
 * without it, everything is analyzed, as the page always did.
 */
export function routeInput(raw: string, assistantOn: boolean): "analyze" | "assistant" {
  const text = raw.trim();
  if (!assistantOn) return "analyze";
  if (!text.includes("\n") && !text.includes(" ") && URL_RE.test(text)) return "analyze";
  if (text.includes("\n") || HTML_RE.test(text)) return "analyze";
  return "assistant";
}

const MAX_TURNS = 40;
const MAX_CHARS = 20_000;

function clip(text: string) {
  return text.length > MAX_CHARS ? `${text.slice(0, MAX_CHARS - 20)}\n[…shortened]` : text;
}

/** A one-line note of an analysis, so the assistant knows what the user saw. */
export function analysisNote(a: Analysis): string {
  const where = a.source_url ?? a.competitor_name ?? "the pasted pricing";
  if (a.plans.length === 0) return `[Analyzed ${where}: ${a.message || "no plans found"}]`;
  return `[Analyzed ${where}: ${a.plans.map((p) => `${p.name} ${p.price}`).join("; ")}]`;
}

/**
 * The conversation as the API takes it: user and assistant turns, oldest
 * first, at most 40, starting and ending with the user. Errors are left out.
 */
export function toTurns(entries: Entry[]): Turn[] {
  const turns: Turn[] = [];
  for (const e of entries) {
    if (e.kind === "user") turns.push({ role: "user", content: clip(e.text) });
    else if (e.kind === "reply") turns.push({ role: "assistant", content: clip(e.text) });
    else if (e.kind === "analysis") turns.push({ role: "assistant", content: analysisNote(e.analysis) });
  }
  let out = turns.slice(-MAX_TURNS);
  while (out.length && out[0].role !== "user") out = out.slice(1);
  return out;
}
