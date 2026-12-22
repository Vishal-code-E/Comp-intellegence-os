import { ApiError } from "./api/client";

export type ErrorKind = "render" | "script" | "promise";

/** A page stuck in a loop must not send the same report forever. */
const MAX_PER_PAGE_LOAD = 5;
const seen = new Set<string>();

// Browser noise that is not a bug in the app and cannot be acted on.
const IGNORED = [/^ResizeObserver loop/, /^Script error\.?$/];

/** Send an unexpected browser error to the API, which logs it (and forwards it
 * to the error tracker when one is configured). Never throws. */
export function reportError(error: unknown, kind: ErrorKind) {
  try {
    // API answers are already logged by the API, with the same request ID.
    if (error instanceof ApiError) return;
    const err = error instanceof Error ? error : null;
    if ((error as { name?: unknown } | null | undefined)?.name === "AbortError") return; // not always an Error instance
    const message = ((err ? `${err.name}: ${err.message}` : String(error)).trim() || "unknown error").slice(0, 500);
    const text = err ? err.message : message;
    if (IGNORED.some((p) => p.test(text)) || seen.has(message) || seen.size >= MAX_PER_PAGE_LOAD) return;
    seen.add(message);
    const digest = (error as { digest?: unknown } | null | undefined)?.digest;
    void fetch("/v1/client-errors", {
      method: "POST",
      headers: { "content-type": "application/json" },
      credentials: "omit",
      keepalive: true, // still sent when the user leaves the broken page
      body: JSON.stringify({
        kind,
        message,
        stack: err?.stack?.slice(0, 6000) ?? null,
        // Path only: query strings can hold invite and verification tokens.
        path: window.location.pathname.slice(0, 300),
        digest: typeof digest === "string" ? digest.slice(0, 100) : null,
      }),
    }).catch(() => {});
  } catch {
    // Reporting must never cause a second error.
  }
}
