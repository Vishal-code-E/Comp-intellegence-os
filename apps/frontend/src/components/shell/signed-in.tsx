"use client";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { useMe } from "@/lib/queries";
import { ErrorBlock, LoadingBlock } from "../query-state";

/** Loads the session (and the CSRF token) before rendering a signed-in page. */
export function SignedIn({ children }: { children: (me: Schemas["MeOut"]) => React.ReactNode }) {
  const me = useMe();
  if (me.isPending) return <div className="mx-auto w-[min(1100px,92%)] py-10"><LoadingBlock label="Loading your account" /></div>;
  if (me.isError) return <div className="mx-auto w-[min(1100px,92%)] py-10"><ErrorBlock error={me.error} onRetry={() => me.refetch()} /></div>;
  return <>{children(me.data)}</>;
}
