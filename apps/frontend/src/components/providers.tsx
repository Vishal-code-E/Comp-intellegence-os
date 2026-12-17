"use client";
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "next-themes";
import * as React from "react";
import { Toaster } from "sonner";
import { ApiError, setCsrfToken } from "@/lib/api/client";
import { toastError } from "@/lib/toast";

function sessionEnded(err: unknown) {
  return err instanceof ApiError && err.status === 401 && err.code === "unauthenticated";
}

function toLogin() {
  setCsrfToken(null);
  const here = window.location.pathname + window.location.search;
  if (!window.location.pathname.startsWith("/login")) {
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
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <QueryClientProvider client={client}>
        {children}
        <Toaster richColors closeButton position="top-right" />
      </QueryClientProvider>
    </ThemeProvider>
  );
}
