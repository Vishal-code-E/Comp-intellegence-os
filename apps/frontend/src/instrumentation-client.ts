import { reportError } from "@/lib/report-error";

// Errors outside React rendering (event handlers, timers, promises). Rendering
// errors are caught by error.tsx and global-error.tsx, which report them.
window.addEventListener("error", (event) => reportError(event.error ?? event.message, "script"));
window.addEventListener("unhandledrejection", (event) => reportError(event.reason, "promise"));
