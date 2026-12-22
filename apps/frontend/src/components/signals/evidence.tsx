import { ExternalLink } from "lucide-react";
import type { Schemas } from "@/lib/api/client";
import { billingUnit, confidenceLabel, hostOf, pageItem, pageItemText, priceText } from "@/lib/events";
import { fmtDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

type Detail = Schemas["FeedEventDetail"];

function sideValue(ev: Detail, side: "before" | "after") {
  const f = ev[side].field;
  const value = side === "before" ? ev.old_value : ev.new_value;
  if (!f && !value) return { price: side === "before" ? "Not listed" : "Removed", unit: "" };
  const shown = f ? { amount_minor: f.amount_minor, currency: f.currency, price_kind: (value?.price_kind as string) ?? "amount" } : value;
  return { price: priceText(shown, ev.field_key), unit: billingUnit(ev.field_key, f ?? value) };
}

/** Text for one side of a release or product-page change. */
function sideText(ev: Detail, side: "before" | "after") {
  const shown = pageItemText(side === "before" ? ev.old_value : ev.new_value);
  return shown ?? { title: side === "before" ? "Not on the page" : "Removed", detail: "" };
}

/** Previous vs confirmed observation (the handoff's evidence screen). Captured
 * page text is rendered as plain text, never as HTML. */
export function ObservationPair({ ev }: { ev: Detail }) {
  const sides = [
    { key: "before" as const, label: "Previous observation", fresh: false },
    { key: "after" as const, label: ev.event_type === "plan_removed" ? "Latest observation" : "Confirmed observation", fresh: true },
  ];
  return (
    <div className="grid gap-4 tablet:grid-cols-2">
      {sides.map(({ key, label, fresh }) => {
        const item = pageItem(ev) ? sideText(ev, key) : null;
        const v = item ? null : sideValue(ev, key);
        return (
          <section key={key} aria-labelledby={`obs-${key}`}
            className={cn("min-w-0 rounded-2xl border p-5 tablet:p-6", fresh ? "border-selected-line bg-selected text-cobalt" : "border-line bg-card")}>
            <h2 id={`obs-${key}`} className="text-[0.88rem] font-normal tracking-normal text-current">{label}</h2>
            {item && <p className="mt-1 text-[1.3rem] font-bold leading-[1.25] tracking-[-0.03em] text-current [overflow-wrap:anywhere]">{item.title}</p>}
            {item?.detail && <p className="mt-1.5 text-current [overflow-wrap:anywhere]">{item.detail}</p>}
            {v && <p className="mt-1 text-[2.4rem] font-bold leading-[1.15] tracking-[-0.055em] text-current tablet:text-[3.3rem]">{v.price}</p>}
            {v?.unit && <p className="mt-1 text-current">{v.unit}</p>}
            <p className="mt-1 text-[0.84rem] text-current">{fmtDateTime(ev[key].captured_at)}</p>
          </section>
        );
      })}
    </div>
  );
}

function Line({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 border-b border-line py-[15px] last:border-0">
      <dt className="text-steel">{label}</dt>
      <dd className="min-w-0 text-right font-bold [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

export function SourceEvidence({ ev }: { ev: Detail }) {
  const f = ev.after.field ?? ev.before.field;
  return (
    <section aria-labelledby="evidence-title" className="rounded-2xl border border-line bg-card p-5 tablet:p-6">
      <h2 id="evidence-title" className="text-[1.45rem] font-bold leading-[1.16] tracking-[-0.045em]">Source evidence</h2>
      <dl className="mt-2">
        <Line label="Source">
          <a href={ev.source_url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-cobalt hover:underline">
            <span className="sr-only">Evidence URL: </span>{hostOf(ev.source_url)} <ExternalLink aria-hidden className="size-3.5" />
          </a>
        </Line>
        {f?.evidence_location && <Line label="Location on page"><span className="font-mono text-[0.84rem] font-normal">{f.evidence_location}</span></Line>}
        {f?.currency && <Line label="Currency">{f.currency}</Line>}
        <Line label="Extraction confidence">{confidenceLabel(ev.confidence)}</Line>
        <Line label="Confirmation">
          {ev.confirmations >= 2 ? `${ev.confirmations} consecutive observations` : "Single observation"}
        </Line>
        <Line label="First seen">{fmtDateTime(ev.first_seen_at)}</Line>
      </dl>
      <details className="mt-3">
        <summary className="cursor-pointer font-bold text-cobalt">View captured values</summary>
        <div className="mt-3 grid gap-3 tablet:grid-cols-2">
          {(["before", "after"] as const).map((k) => {
            const side = ev[k];
            return (
              <div key={k} className="min-w-0 rounded-xl bg-mist p-4 text-[0.88rem]">
                <h3 className="mb-2 font-bold">{k === "before" ? "Before" : "After"}</h3>
                <dl className="grid grid-cols-[8.5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5">
                  <dt className="text-steel">As shown</dt>
                  <dd className="[overflow-wrap:anywhere]">{side.field ? `“${side.field.raw_value}”` : "Not on the page"}</dd>
                  <dt className="text-steel">Observed</dt><dd>{fmtDateTime(side.captured_at)}</dd>
                  {side.field && <><dt className="text-steel">Method</dt><dd>{side.field.method}</dd></>}
                  {side.evidence_ref && <><dt className="text-steel">Snapshot</dt><dd className="break-all font-mono text-[0.78rem]">{side.evidence_ref}</dd></>}
                  <dt className="text-steel">Parser</dt><dd className="font-mono text-[0.78rem]">{side.parser_version}</dd>
                </dl>
              </div>
            );
          })}
        </div>
      </details>
    </section>
  );
}
