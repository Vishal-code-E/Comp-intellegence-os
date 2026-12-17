import { toast } from "sonner";
import { ApiError } from "./api/client";
import { explainError } from "./explain";

/** Error toast with the plain explanation and the request ID for support. */
export function toastError(err: unknown, fallbackTitle?: string) {
  const { title, detail } = explainError(err);
  const rid = err instanceof ApiError ? err.requestId : null;
  toast.error(fallbackTitle ?? title, {
    description: [fallbackTitle ? title : null, detail || null, rid ? `Request ID: ${rid}` : null].filter(Boolean).join(" · "),
  });
}
