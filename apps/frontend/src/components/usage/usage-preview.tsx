"use client";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { fmtDate, fmtInterval, fmtMoneyMinor } from "@/lib/format";
import { useUsagePreview } from "@/lib/queries";
import { intervalOptions } from "../onboarding/add-pages-form";
import { Alert } from "../ui/alert";
import { Button } from "../ui/button";
import { Field, Input, Select } from "../ui/input";

export function UsagePreview({ orgId, minInterval }: { orgId: string; minInterval: number | null | undefined }) {
  const preview = useUsagePreview(orgId);
  const options = intervalOptions(minInterval);
  const [count, setCount] = React.useState(10);
  const [interval, setInterval] = React.useState(options[0]);
  const r = preview.data;

  return (
    <div className="grid gap-4">
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => {
        e.preventDefault();
        preview.mutate({ add: [{ interval_seconds: interval, count }] });
      }}>
        <div className="w-32"><Field label="New pages" htmlFor="pv-count">
          <Input id="pv-count" type="number" min={1} max={1000} value={count} onChange={(e) => setCount(Math.max(1, Number(e.target.value) || 1))} />
        </Field></div>
        <div className="w-44"><Field label="Checked" htmlFor="pv-interval">
          <Select id="pv-interval" value={interval} onChange={(e) => setInterval(Number(e.target.value))}>
            {options.map((s) => <option key={s} value={s}>{fmtInterval(s)}</option>)}
          </Select>
        </Field></div>
        <Button type="submit" variant="secondary" disabled={preview.isPending}>{preview.isPending ? "Calculating…" : "Preview usage"}</Button>
      </form>
      {r && <PreviewResult r={r} />}
    </div>
  );
}

function PreviewResult({ r }: { r: Schemas["UsagePreviewOut"] }) {
  const o = r.options;
  return (
    <div className="grid gap-3" aria-live="polite" data-testid="usage-preview">
      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <div><dt className="text-muted-foreground">This cycle ({Math.round(r.cycle.days)} days)</dt><dd className="text-lg font-semibold">{r.proposed.current_cycle_checks.toLocaleString()}</dd></div>
        <div><dt className="text-muted-foreground">Next cycle ({Math.round(r.next_cycle.days)} days)</dt><dd className="text-lg font-semibold">{r.proposed.next_cycle_checks.toLocaleString()}</dd></div>
        <div><dt className="text-muted-foreground">Allowance per cycle</dt><dd className="text-lg font-semibold">{(r.allowance ?? 0).toLocaleString()}</dd></div>
        <div><dt className="text-muted-foreground">Active pages</dt><dd className="text-lg font-semibold">{r.pages.requested} / {r.pages.limit ?? 0}</dd></div>
      </dl>
      {r.fits ? (
        <Alert tone="info" title="This fits your plan">
          Projected {r.proposed.projected_checks.toLocaleString()} checks per cycle within {(r.allowance ?? 0).toLocaleString()}.
          {r.proposed.projected_exhaustion_at && ` At this rate this cycle's checks run out on ${fmtDate(r.proposed.projected_exhaustion_at)}.`}
        </Alert>
      ) : (
        <Alert tone="warning" title={r.shortfall > 0 ? `Short by ${r.shortfall.toLocaleString()} checks per cycle` : "This doesn't fit your plan"}>
          <ul className="list-disc space-y-1 pl-5">
            {!r.pages.fits && <li>Needs {r.pages.requested} active pages; your limit is {r.pages.limit ?? 0}.</li>}
            {r.interval_violations.map((v, i) => <li key={i}>Fastest schedule on your plan is {fmtInterval(v.minimum).toLowerCase()}.</li>)}
            {o && <>
              <li>Cut {o.reduce_checks_by.toLocaleString()} checks per cycle
                {o.min_interval_to_fit ? `, for example by checking ${fmtInterval(o.min_interval_to_fit).toLowerCase()}` : ""}
                {o.max_new_watches_at_interval !== null ? ` or adding at most ${o.max_new_watches_at_interval} pages at this interval` : ""}.</li>
              <li>Or add {o.addon_packs_needed} × 1,000-check pack{o.addon_packs_needed === 1 ? "" : "s"}
                {o.addon_price_minor !== null ? ` (${fmtMoneyMinor(o.addon_price_minor)} per month)` : ""}.</li>
            </>}
          </ul>
        </Alert>
      )}
    </div>
  );
}
