"use client";
import { ExternalLink, Loader2 } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { EmptyBlock } from "@/components/query-state";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { ApiError, type Schemas } from "@/lib/api/client";
import { type Analysis, INPUT_KIND_LABEL, matchCompetitor, siteLabel } from "@/lib/analyze";
import { explainError } from "@/lib/explain";
import { useCompetitors, useCreateCompetitor, useCreateWatch } from "@/lib/queries";
import { can, requiredRoles, type Role } from "@/lib/roles";

/**
 * One analysis: candidate websites to choose from, or the plans and
 * highlights, then "Track price changes" through the normal competitor and
 * watch endpoints (so entitlements and quotas apply there).
 */
export function Result({ analysis: a, typedName, orgId, role, readOnly, onChoose, onPasteInstead }: {
  analysis: Analysis; typedName: string | null; orgId: string; role: Role; readOnly: boolean;
  onChoose: (site: string) => void; onPasteInstead: () => void;
}) {
  const heading = React.useRef<HTMLHeadingElement>(null);
  React.useEffect(() => { heading.current?.focus(); }, []);
  const name = typedName ?? a.competitor_name;

  if (a.status === "choose") {
    return (
      <Card className="grid gap-4 p-5 tablet:p-6">
        <h2 ref={heading} tabIndex={-1} className="text-[1.3rem] font-bold tracking-[-0.045em] outline-none">
          Which website is {name}?
        </h2>
        <p className="text-steel">{a.message}</p>
        <ul className="flex flex-wrap gap-2.5" aria-label="Matching websites">
          {a.candidates.map((site) => (
            <li key={site}>
              <Button variant="outline" onClick={() => onChoose(site)}>{siteLabel(site)}</Button>
            </li>
          ))}
        </ul>
        <p className="text-[0.9rem] text-steel">
          Not listed? <Button variant="link" className="p-0" onClick={onPasteInstead}>Paste the pricing page link</Button> instead.
        </p>
      </Card>
    );
  }

  if (a.plans.length === 0) {
    const unreachable = a.status === "blocked" || a.status === "not_found" || a.status === "invalid";
    return (
      <div className="grid gap-3">
        <h2 ref={heading} tabIndex={-1} className="sr-only">No plans found</h2>
        {unreachable ? (
          <Alert tone="warning" title={a.status === "blocked" ? "This site doesn't allow automated reading" : "We couldn't analyze that"}>
            <p>{a.message}</p>
            <Button variant="outline" size="sm" className="mt-2" onClick={onPasteInstead}>Paste the text instead</Button>
          </Alert>
        ) : (
          <EmptyBlock title="No pricing plans found">
            <p>{a.message} Copy the plan names and prices from the page and paste them here.</p>
          </EmptyBlock>
        )}
        <Notes analysis={a} />
      </div>
    );
  }

  return (
    <div className="grid gap-5">
      <div className="grid gap-1.5">
        <h2 ref={heading} tabIndex={-1} className="text-[1.45rem] font-bold leading-[1.16] tracking-[-0.045em] outline-none">
          {name ? `${name} pricing` : "Pricing from your paste"}
        </h2>
        <p className="text-[0.93rem] text-steel [overflow-wrap:anywhere]">
          {a.source_url ? (
            <>
              {INPUT_KIND_LABEL[a.input_kind]}{" "}
              <a href={a.source_url} target="_blank" rel="noreferrer noopener" className="font-bold text-cobalt">
                {a.source_url}<ExternalLink aria-hidden className="ml-1 inline size-3.5" /><span className="sr-only"> (opens in a new tab)</span>
              </a>
            </>
          ) : INPUT_KIND_LABEL[a.input_kind]}
        </p>
      </div>
      {a.status === "partial" && <Alert tone="warning" title="Some values were unclear">{a.message}</Alert>}
      {a.highlights.length > 0 && (
        <Card className="p-5 tablet:p-6">
          <h3 className="mb-2.5 font-bold">Highlights</h3>
          <ul className="grid gap-1.5 pl-5 [list-style:disc]" data-testid="analysis-highlights">
            {a.highlights.map((h) => <li key={h}>{h}</li>)}
          </ul>
        </Card>
      )}
      <ul className="grid gap-4 tablet:grid-cols-2 wide:grid-cols-4" aria-label="Plans" data-testid="analysis-plans">
        {a.plans.map((p, i) => <PlanCard key={`${p.name}-${i}`} plan={p} />)}
      </ul>
      {a.can_track && a.source_url
        ? <Track analysis={a} name={name} orgId={orgId} role={role} readOnly={readOnly} />
        : <p className="text-[0.9rem] text-steel">Pasted pricing can&apos;t be tracked. To watch for changes, analyze the pricing page&apos;s link.</p>}
      <Notes analysis={a} />
    </div>
  );
}

function PlanCard({ plan: p }: { plan: Schemas["AnalyzedPlan"] }) {
  const details = [
    p.pricing_unit === "per_seat" ? "Per user" : null,
    p.trial_days ? `${p.trial_days}-day free trial` : null,
    p.kind === "amount" && p.confidence < 0.8 ? "Value unclear: check the page" : null,
  ].filter(Boolean) as string[];
  return (
    <li className="grid content-start gap-1.5 rounded-2xl border border-line bg-card p-5">
      <h3 className="font-bold">{p.name}</h3>
      <p className="text-[1.45rem] font-bold leading-[1.2] tracking-[-0.05em]">{p.price}</p>
      {details.length > 0 && <p className="text-[0.86rem] text-steel">{details.join(" · ")}</p>}
    </li>
  );
}

function Notes({ analysis: a }: { analysis: Analysis }) {
  if (a.warnings.length === 0 && a.tried_urls.length === 0) return null;
  return (
    <details className="text-[0.86rem] text-steel">
      <summary className="cursor-pointer font-bold">What we checked</summary>
      <ul className="mt-2 grid gap-1 pl-5 [list-style:disc] [overflow-wrap:anywhere]">
        {a.tried_urls.map((u) => <li key={`t-${u}`}>Read {u}</li>)}
        {a.warnings.map((w, i) => <li key={`w-${i}`}>{w}</li>)}
      </ul>
    </details>
  );
}

type TrackOutcome = { ok: true; watchId: string } | { ok: false; title: string; detail: string; duplicate: boolean };

function Track({ analysis: a, name, orgId, role, readOnly }: {
  analysis: Analysis; name: string | null; orgId: string; role: Role; readOnly: boolean;
}) {
  const competitors = useCompetitors(orgId);
  const createCompetitor = useCreateCompetitor(orgId, { silent: true });
  const createWatch = useCreateWatch(orgId, { silent: true });
  const [competitorName, setCompetitorName] = React.useState(name ?? siteLabel(a.website ?? ""));
  const [outcome, setOutcome] = React.useState<TrackOutcome | null>(null);
  const [busy, setBusy] = React.useState(false);
  const created = React.useRef<string | null>(null);

  if (!can(role, "manageWatches", readOnly)) {
    return <p className="text-[0.9rem] text-steel">To track this page, ask an {requiredRoles("manageWatches")}.</p>;
  }
  if (competitors.isPending) return null;

  const existing = matchCompetitor(competitors.data ?? [], a.website);
  const canCreate = can(role, "manageCompetitors", readOnly);
  const site = siteLabel(a.website ?? a.source_url ?? "");

  async function track() {
    setBusy(true);
    setOutcome(null);
    try {
      let competitorId = existing?.id ?? created.current;
      if (!competitorId) {
        const c = await createCompetitor.mutateAsync({ name: competitorName.trim(), website: a.website ?? undefined });
        competitorId = created.current = c.id;
      }
      const watch = await createWatch.mutateAsync({ competitor_id: competitorId, url: a.source_url! });
      setOutcome({ ok: true, watchId: watch.id });
    } catch (err) {
      setOutcome({ ok: false, ...explainError(err), duplicate: err instanceof ApiError && err.code === "duplicate_watch" });
    } finally {
      setBusy(false);
    }
  }

  if (outcome?.ok) {
    return (
      <Alert tone="info" title="Tracking started">
        <p>The first observation is pending. Confirmed price changes will appear in the change feed.</p>
        <Link className="mt-1 inline-block font-bold text-cobalt" href={`/orgs/${orgId}/watchlist/${outcome.watchId}`}>View this page&apos;s history</Link>
      </Alert>
    );
  }

  if (!existing && !canCreate && !created.current) {
    return (
      <p className="text-[0.9rem] text-steel">
        No competitor in this workspace uses {site}. Ask an {requiredRoles("manageCompetitors")} to add it, then track this page.
      </p>
    );
  }

  return (
    <Card className="grid gap-4 p-5 tablet:p-6">
      <div className="grid gap-1">
        <h3 className="font-bold">Track price changes</h3>
        <p className="text-[0.9rem] text-steel">
          {existing
            ? <>We&apos;ll check this page on your plan&apos;s schedule and add it to <strong className="text-ink">{existing.name}</strong>.</>
            : <>We&apos;ll check this page on your plan&apos;s schedule and add {site} as a new competitor.</>}
          {" "}Each check counts toward your plan&apos;s allowance.
        </p>
      </div>
      {!existing && !created.current && (
        <Field label="Competitor name" htmlFor="track-name" className="tablet:max-w-[360px]">
          <Input id="track-name" value={competitorName} maxLength={200} onChange={(e) => setCompetitorName(e.target.value)} />
        </Field>
      )}
      {outcome && !outcome.ok && (
        <Alert tone={outcome.duplicate ? "info" : "danger"} title={outcome.title}>
          {outcome.detail && <p>{outcome.detail}</p>}
          {outcome.duplicate && <Link className="mt-1 inline-block font-bold text-cobalt" href={`/orgs/${orgId}/watchlist`}>Open the watchlist</Link>}
        </Alert>
      )}
      <div>
        <Button size="lg" onClick={track} disabled={busy || (!existing && !created.current && !competitorName.trim())}>
          {busy && <Loader2 aria-hidden className="animate-spin" />}
          {busy ? "Starting…" : "Track price changes"}
        </Button>
      </div>
    </Card>
  );
}
