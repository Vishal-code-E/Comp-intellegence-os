"use client";
import type { UseQueryResult } from "@tanstack/react-query";
import { RotateCw } from "lucide-react";
import * as React from "react";
import { ApiError } from "@/lib/api/client";
import { explainError } from "@/lib/explain";
import { Alert } from "./ui/alert";
import { Button } from "./ui/button";
import { Skeleton } from "./ui/skeleton";

export function LoadingBlock({ label = "Loading", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="grid gap-2">
      <span className="sr-only">{label}…</span>
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-12 w-full" />)}
    </div>
  );
}

export function ErrorBlock({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { title, detail } = explainError(error);
  const rid = error instanceof ApiError ? error.requestId : null;
  return (
    <Alert tone="danger" title={title}>
      {detail && <p>{detail}</p>}
      {rid && <p className="mt-1 font-mono text-[0.78rem]">Request ID: {rid}</p>}
      {onRetry && (
        <Button variant="outline" size="sm" className="mt-2" onClick={onRetry}>
          <RotateCw aria-hidden /> Try again
        </Button>
      )}
    </Alert>
  );
}

export function EmptyBlock({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="grid place-items-center gap-2 rounded-2xl border border-line bg-white px-6 py-10 text-center">
      <p className="text-[1.05rem] font-bold tracking-[-0.03em]">{title}</p>
      {children && <div className="max-w-[46ch] text-[0.93rem] text-steel">{children}</div>}
    </div>
  );
}

/** Loading, error and empty states for one query; renders children with data. */
export function QueryState<T>({ query, isEmpty, empty, loadingLabel, children }: {
  query: UseQueryResult<T>;
  isEmpty?: (data: T) => boolean;
  empty?: React.ReactNode;
  loadingLabel?: string;
  children: (data: T) => React.ReactNode;
}) {
  if (query.isPending) return <LoadingBlock label={loadingLabel} />;
  if (query.isError) return <ErrorBlock error={query.error} onRetry={() => query.refetch()} />;
  if (isEmpty?.(query.data) && empty) return <>{empty}</>;
  return <>{children(query.data)}</>;
}
