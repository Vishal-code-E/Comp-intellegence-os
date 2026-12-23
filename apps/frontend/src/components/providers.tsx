"use client";
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as React from "react";
import { Toaster } from "sonner";
import { ApiError, setCsrfToken } from "@/lib/api/client";
import { toastError } from "@/lib/toast";

function sessionEnded(err: unknown) {
  return err instanceof ApiError && err.status === 401 && err.code === "unauthenticated";
}

/** Public pages that handle being signed out themselves: a 401 there is
 * expected, not an ended session. */
const SIGNED_OUT_OK = [
  "/login", "/register", "/forgot-password", "/reset-password", "/verify-email", "/invites/",
  "/contact", "/terms", "/privacy", "/refunds",
];

export function expectsSignedOut(pathname: string) {
  return pathname === "/" || SIGNED_OUT_OK.some((p) => pathname === p || pathname.startsWith(p.endsWith("/") ? p : `${p}/`));
}

function toLogin() {
  setCsrfToken(null);
  const here = window.location.pathname + window.location.search;
  if (!expectsSignedOut(window.location.pathname)) {
    window.location.assign(`/login?expired=1&next=${encodeURIComponent(here)}`);
  }
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = React.useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            refetchOnWindowFocus: true,
            retry: (n, err) => !(err instanceof ApiError && err.status >= 400 && err.status < 500) && n < 2,
          },
        },
        queryCache: new QueryCache({ onError: (err) => sessionEnded(err) && toLogin() }),
        mutationCache: new MutationCache({
          onError: (err, _vars, _ctx, mutation) => {
            if (sessionEnded(err)) return toLogin();
            if (!mutation.meta?.silent) toastError(err);
          },
        }),
      }),
  );
  return (
    <QueryClientProvider client={client}>
      {children}
      {/* Prototype toast: navy, bottom centre. Errors keep their rich colours. */}
      <Toaster richColors position="bottom-center"
        toastOptions={{ classNames: { default: "!bg-navy !text-white !border-navy dark:!border-line !rounded-xl !font-sans" } }} />
    </QueryClientProvider>
  );
}
