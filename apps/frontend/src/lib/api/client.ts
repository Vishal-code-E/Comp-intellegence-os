import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/** Error raised for every non-2xx API answer (body: {code, message, request_id, details}). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null,
    readonly details: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

// The synchronizer CSRF token comes from /v1/auth/me (and login). It lives in
// memory only; the session itself is an HttpOnly cookie the page cannot read.
let csrfToken: string | null = null;
export function setCsrfToken(token: string | null) {
  csrfToken = token;
}

const csrf: Middleware = {
  onRequest({ request }) {
    if (UNSAFE.has(request.method) && csrfToken) request.headers.set("X-CSRF-Token", csrfToken);
    return request;
  },
};

// Same-origin: /v1/* is proxied to the API by next.config rewrites.
export const api = createClient<paths>({ baseUrl: "", credentials: "same-origin" });
api.use(csrf);

type Result<T> = { data?: T; error?: unknown; response: Response };

function toError(error: unknown, response: Response): ApiError {
  const requestId = response.headers.get("x-request-id");
  const body = (error ?? {}) as Record<string, unknown>;
  if (typeof body.code === "string") {
    return new ApiError(response.status, body.code, String(body.message ?? body.code),
      (body.request_id as string) ?? requestId, body.details ?? null);
  }
  // FastAPI HTTPException bodies ({detail}) from the research/admin routes.
  const detail = typeof body.detail === "string" ? body.detail : response.statusText || "request failed";
  return new ApiError(response.status, `http_${response.status}`, detail, requestId, body.detail ?? null);
}

/** Resolve an openapi-fetch call to its data, or throw ApiError. */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  let result: Result<T>;
  try {
    result = await call;
  } catch {
    throw new ApiError(0, "network_error", "The service could not be reached. Check your connection.", null);
  }
  if (!result.response.ok) throw toError(result.error, result.response);
  return result.data as T;
}
