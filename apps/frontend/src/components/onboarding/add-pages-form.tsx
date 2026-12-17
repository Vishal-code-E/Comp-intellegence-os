"use client";
import { CircleCheck, Plus, Trash2, XCircle } from "lucide-react";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { explainError } from "@/lib/explain";
import { fmtInterval } from "@/lib/format";
import { useCreateWatch } from "@/lib/queries";
import { StatusBadge } from "../status-badge";
import { Button } from "../ui/button";
import { Field, Input, Select } from "../ui/input";

const PAGE_TYPES = [
  { value: "pricing", label: "Pricing page", supported: true },
  { value: "product", label: "Product page (not extracted yet)", supported: false },
  { value: "changelog", label: "Changelog (not extracted yet)", supported: false },
] as const;
const INTERVALS = [3600, 6 * 3600, 12 * 3600, 86400, 7 * 86400];

type Row = { key: number; url: string; type: string; interval: number };
type Outcome = { ok: true; watch: Schemas["WatchOut"] } | { ok: false; title: string; detail: string };

export function intervalOptions(floor: number | null | undefined) {
  const min = floor ?? 86400;
  return INTERVALS.filter((s) => s >= min);
}

export function AddPagesForm({ orgId, competitorId, minInterval, onAdded }: {
  orgId: string; competitorId: string; minInterval: number | null | undefined; onAdded?: () => void;
}) {
  const create = useCreateWatch(orgId);
  const options = intervalOptions(minInterval);
  const next = React.useRef(1);
  const [rows, setRows] = React.useState<Row[]>([{ key: 0, url: "", type: "pricing", interval: options[0] }]);
  const [outcomes, setOutcomes] = React.useState<Record<number, Outcome>>({});
  const [busy, setBusy] = React.useState(false);

  const update = (key: number, patch: Partial<Row>) => setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    const results: Record<number, Outcome> = { ...outcomes };
    for (const row of rows) {
      if (!row.url.trim() || results[row.key]?.ok) continue;
      try {
        const watch = await create.mutateAsync({ competitor_id: competitorId, url: row.url.trim(), interval_seconds: row.interval });
        results[row.key] = { ok: true, watch };
      } catch (err) {
        results[row.key] = { ok: false, ...explainError(err) };
      }
    }
    setOutcomes(results);
    setBusy(false);
    if (Object.values(results).some((o) => o.ok)) onAdded?.();
  }

  return (
    <form onSubmit={submit} className="grid gap-4" aria-label="Pages to monitor">
      {rows.map((row, i) => {
        const outcome = outcomes[row.key];
        const n = i + 1;
        return (
          <fieldset key={row.key} className="grid gap-3 rounded-lg border p-4">
            <legend className="px-1 text-sm font-medium">Page {n}</legend>
            <div className="grid gap-3 md:grid-cols-[1fr_12rem_10rem]">
              <Field label="Public URL" htmlFor={`url-${row.key}`}>
                <Input id={`url-${row.key}`} type="url" inputMode="url" placeholder="https://competitor.com/pricing"
                  value={row.url} disabled={outcome?.ok} aria-invalid={outcome && !outcome.ok ? true : undefined}
                  onChange={(e) => { update(row.key, { url: e.target.value }); setOutcomes(({ [row.key]: _, ...rest }) => rest); }} />
              </Field>
              <Field label="Page type" htmlFor={`type-${row.key}`}>
                <Select id={`type-${row.key}`} value={row.type} disabled={outcome?.ok} onChange={(e) => update(row.key, { type: e.target.value })}>
                  {PAGE_TYPES.map((t) => <option key={t.value} value={t.value} disabled={!t.supported}>{t.label}</option>)}
                </Select>
              </Field>
              <Field label="Check" htmlFor={`interval-${row.key}`}>
                <Select id={`interval-${row.key}`} value={row.interval} disabled={outcome?.ok}
                  onChange={(e) => update(row.key, { interval: Number(e.target.value) })}>
                  {options.map((s) => <option key={s} value={s}>{fmtInterval(s)}</option>)}
                </Select>
              </Field>
            </div>
            {outcome?.ok && (
              <p role="status" className="flex flex-wrap items-center gap-2 text-sm">
                <CircleCheck className="size-4 text-emerald-700 dark:text-emerald-400" aria-hidden /> Added
                <StatusBadge status={outcome.watch.status} /> <span className="text-muted-foreground">{outcome.watch.url}</span>
              </p>
            )}
            {outcome && !outcome.ok && (
              <div role="alert" className="flex gap-2 text-sm">
                <XCircle className="mt-0.5 size-4 shrink-0 text-red-700 dark:text-red-400" aria-hidden />
                <div><p className="font-medium">{outcome.title}</p>{outcome.detail && <p className="text-muted-foreground">{outcome.detail}</p>}</div>
              </div>
            )}
            {rows.length > 1 && !outcome?.ok && (
              <Button type="button" variant="ghost" size="sm" className="justify-self-start"
                onClick={() => setRows((rs) => rs.filter((r) => r.key !== row.key))}>
                <Trash2 aria-hidden /> Remove page {n}
              </Button>
            )}
          </fieldset>
        );
      })}
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" onClick={() => setRows((rs) => [...rs, { key: next.current++, url: "", type: "pricing", interval: options[0] }])}>
          <Plus aria-hidden /> Another page
        </Button>
        <Button type="submit" disabled={busy || rows.every((r) => !r.url.trim() || outcomes[r.key]?.ok)}>
          {busy ? "Checking pages…" : "Check and add pages"}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        Each address is checked for safety and against the site&apos;s robots.txt before it is added.
      </p>
    </form>
  );
}
