"use client";
import * as React from "react";
import { Button } from "@/components/ui/button";
import { reportError } from "@/lib/report-error";

/** Shown when a page fails to render, instead of a blank screen. */
export function ErrorScreen({ error, retry }: { error: unknown; retry: () => void }) {
  React.useEffect(() => reportError(error, "render"), [error]);
  return (
    <div role="alert" className="mx-auto flex min-h-[60vh] max-w-md flex-col items-center justify-center gap-4 p-6 text-center">
      <h1 className="text-2xl font-bold text-ink">This page didn&apos;t load</h1>
      <p className="text-body">Something went wrong on our side. Your data is safe. Try again, or come back in a few minutes.</p>
      <Button onClick={() => retry()}>Try again</Button>
    </div>
  );
}
