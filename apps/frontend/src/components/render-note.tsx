import type { Schemas } from "@/lib/api/client";

export type RenderStatus = NonNullable<Schemas["WatchOut"]["render_status"]>;

type Note = { text: string; tone: "info" | "warning" | "danger" };

/** Plain explanations for pages that need JavaScript rendering. */
export const RENDER_NOTES: Record<RenderStatus, Note> = {
  rendered: { text: "Prices load with JavaScript, so this page is checked in an isolated browser.", tone: "info" },
  render_unavailable: { text: "This page needs a browser to show prices, and the browser renderer is unavailable right now. Nothing was charged.", tone: "warning" },
  render_timeout: { text: "The page took too long to load in the browser. We'll try again on the next check.", tone: "warning" },
  render_request_limit: { text: "The page loads too many resources to render within our limits.", tone: "warning" },
  render_failed: { text: "The browser couldn't render this page. We'll try again on the next check.", tone: "warning" },
  render_blocked: { text: "Rendering stopped because the page tried to reach a blocked or unsafe address, or the site challenged the browser. We don't bypass this.", tone: "danger" },
  render_interrupted: { text: "The last render was interrupted. We'll try again on the next check.", tone: "warning" },
  render_content_unavailable: { text: "The page rendered, but no prices could be read from it.", tone: "warning" },
  render_shared_slot_unavailable: { text: "This page was rendered for other workspaces, but your browser allowance couldn't be reserved for that check.", tone: "warning" },
  no_browser_allowance: { text: "This page needs browser rendering, which your plan doesn't include.", tone: "warning" },
  browser_seconds_exhausted: { text: "This cycle's browser time is used up. Checks of this page resume after the reset.", tone: "warning" },
  source_cost_cap_reached: { text: "This page reached today's cost limit for browser rendering. Checks resume tomorrow.", tone: "warning" },
};

const TONE = {
  info: "text-muted-foreground",
  warning: "text-amber-800 dark:text-amber-300",
  danger: "text-red-700 dark:text-red-400",
} as const;

export function RenderNote({ status }: { status: Schemas["WatchOut"]["render_status"] }) {
  if (!status) return null;
  const note = RENDER_NOTES[status];
  return (
    <p className={`mt-1 max-w-64 text-xs ${TONE[note.tone]}`} data-testid="render-note" data-render-status={status}>
      <span className="font-medium">Browser rendering: </span>{note.text}
    </p>
  );
}
