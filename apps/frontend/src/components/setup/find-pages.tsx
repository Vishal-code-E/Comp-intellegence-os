"use client";
import { useQueryClient } from "@tanstack/react-query";
import { CircleCheck, Loader2, ScanSearch, XCircle } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { StatusBadge } from "@/components/status-badge";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/input";
import { api, type Schemas, unwrap } from "@/lib/api/client";
import {
  comparableUrl, MONITORABLE, PAGE_TYPE_LABEL, prepareCandidates, reasonText, relevance, roughChecks,
} from "@/lib/discovery";
import { hostOf } from "@/lib/events";
import { explainDiscovery, explainError } from "@/lib/explain";
import { fmtDate, fmtInterval } from "@/lib/format";
import {
  useCompetitors, useCreateCompetitor, useDiscovery, useStartDiscovery, useSubscription, useUpdateCompetitor, useUsagePreview, useWatches,
} from "@/lib/queries";
import { can, requiredRoles, type Role } from "@/lib/roles";
import { cn } from "@/lib/utils";
import { AddPagesForm, intervalOptions } from "@/components/onboarding/add-pages-form";
import { CompetitorForm } from "@/components/onboarding/competitor-form";

type Step = "find" | "select" | "review" | "done";
type Outcome = { ok: true; watch: Schemas["WatchOut"] } | { ok: false; title: string; detail: string };

const STEP_INDEX: Record<Step, number> = { find: 1, select: 2, review: 3, done: 3 };

export function Panel({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("grid gap-[18px] rounded-2xl border border-line bg-white p-[clamp(22px,4vw,40px)] shadow-soft [overflow-wrap:anywhere]", className)}>{children}</div>;
}

export function PanelIntro({ title, children, icon = true }: { title: string; children?: React.ReactNode; icon?: boolean }) {
  return (
    <div className="grid gap-2.5">
      {icon && <span aria-hidden className="grid size-12 place-items-center rounded-[13px] bg-[#e8efff] text-cobalt"><ScanSearch className="size-6" /></span>}
      <h2 className="text-[clamp(1.6rem,2.4vw,2.1rem)] font-bold leading-[1.16] tracking-[-0.05em]">{title}</h2>
      {children && <p className="text-steel">{children}</p>}
    </div>
  );
}

/**
 * MON-02 page discovery: choose or add a competitor, let the server suggest
 * pages (the browser never fetches the competitor), select deliberately,
 * review the projected checks from the server, then confirm. Watches start
 * with a pending baseline. Retries reuse each page's idempotency key, so a
 * repeated confirm never creates duplicates.
 */
export function FindPages({ orgId, role, readOnly, onStepChange, doneHref, onAdded }: {
  orgId: string; role: Role; readOnly: boolean; onStepChange?: (index: number) => void; doneHref?: string; onAdded?: () => void;
}) {
  const qc = useQueryClient();
  const competitors = useCompetitors(orgId);
  const watches = useWatches(orgId);
  const sub = useSubscription(orgId);
  const createCompetitor = useCreateCompetitor(orgId);
  const updateCompetitor = useUpdateCompetitor(orgId);
  const start = useStartDiscovery(orgId);
  const preview = useUsagePreview(orgId);

  const canDiscover = can(role, "manageCompetitors", readOnly);
  const canWatch = can(role, "manageWatches", readOnly);
  const [step, setStep] = React.useState<Step>("find");
  const [mode, setMode] = React.useState<"existing" | "new">("new");
  const [competitorId, setCompetitorId] = React.useState("");
  const [name, setName] = React.useState("");
  const [website, setWebsite] = React.useState("");
  const [manual, setManual] = React.useState(false);
  const [jobId, setJobId] = React.useState<string | null>(null);
  const [formError, setFormError] = React.useState<{ title: string; detail: string } | null>(null);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [interval, setInterval] = React.useState<number | null>(null);
  const [outcomes, setOutcomes] = React.useState<Record<string, Outcome>>({});
  const [creating, setCreating] = React.useState(false);
  const keys = React.useRef(new Map<string, string>());

  const discovery = useDiscovery(orgId, competitorId || null, jobId);
  const list = competitors.data ?? [];
  const competitor = list.find((c) => c.id === competitorId);
  const options = intervalOptions(sub.data?.effective_limits.min_interval_seconds);
  const chosenInterval = interval ?? options[0];
  const watchedUrls = (watches.data ?? []).filter((w) => w.status !== "archived").map((w) => w.url);
  const result = discovery.data;
  const candidates = result?.status === "completed" ? prepareCandidates(result.candidates, watchedUrls) : [];
  const picked = candidates.filter((c) => selected.has(c.key));

  React.useEffect(() => { onStepChange?.(STEP_INDEX[step]); }, [step, onStepChange]);
  // Default to "existing competitor" when the workspace already has some,
  // decided once on first load so later list refreshes never flip the mode.
  const defaulted = React.useRef(false);
  React.useEffect(() => {
    if (defaulted.current || !competitors.isSuccess) return;
    defaulted.current = true;
    if (competitors.data.length > 0) setMode("existing");
  }, [competitors.isSuccess, competitors.data]);
  React.useEffect(() => {
    if (result?.status === "completed" && step === "find") setStep("select");
  }, [result?.status, step]);

  const searching = start.isPending || createCompetitor.isPending || updateCompetitor.isPending || result?.status === "queued";
  const failed = result?.status === "failed" ? explainDiscovery(result.reason) : null;

  async function find(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    setJobId(null);
    setSelected(new Set());
    setOutcomes({});
    try {
      let id = competitorId;
      if (mode === "new") {
        const created = await createCompetitor.mutateAsync({ name: name.trim(), website: website.trim() });
        id = created.id;
        setCompetitorId(id);
        setMode("existing");
      } else if (competitor && !competitor.website) {
        await updateCompetitor.mutateAsync({ competitorId: id, body: { website: website.trim() } });
      }
      const job = await start.mutateAsync(id);
      setJobId(job.job_id);
    } catch (err) {
      setFormError(explainError(err));
    }
  }

  function toggle(key: string) {
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  }

  function review() {
    setStep("review");
    preview.mutate({ add: [{ interval_seconds: chosenInterval, count: picked.length }] });
  }

  async function confirm() {
    setCreating(true);
    const next: Record<string, Outcome> = { ...outcomes };
    for (const c of picked) {
      if (next[c.key]?.ok) continue;
      const key = keys.current.get(c.key) ?? crypto.randomUUID();
      keys.current.set(c.key, key);
      try {
        const watch = await unwrap(api.POST("/v1/orgs/{org_id}/watches", {
          params: { path: { org_id: orgId } },
          body: { competitor_id: competitorId, url: c.url, interval_seconds: chosenInterval },
          headers: { "Idempotency-Key": key },
        }));
        next[c.key] = { ok: true, watch };
      } catch (err) {
        next[c.key] = { ok: false, ...explainError(err) };
      }
      setOutcomes({ ...next });
    }
    setCreating(false);
    await qc.invalidateQueries({ queryKey: ["org", orgId] });
    if (picked.every((c) => next[c.key]?.ok)) setStep("done");
  }

  function reset() {
    setStep("find");
    setJobId(null);
    setSelected(new Set());
    setOutcomes({});
    setManual(false);
    preview.reset();
  }

  if (!canWatch) {
    return (
      <Panel>
        <PanelIntro title="Find pages to monitor" />
        <Alert tone="neutral" title="View only">Adding pages requires the {requiredRoles("manageWatches")} role.</Alert>
      </Panel>
    );
  }

  // ------------------------------------------------------------- find
  if (step === "find") {
    const needsWebsite = mode === "new" || (!!competitor && !competitor.website);
    const chooser = (
      <>
        {list.length > 0 && canDiscover && (
          <fieldset className="flex flex-wrap gap-x-5 gap-y-2">
            <legend className="sr-only">Competitor</legend>
            {(["existing", "new"] as const).map((m) => (
              <label key={m} className="flex items-center gap-2 text-[0.93rem]">
                <input type="radio" name="competitor-mode" className="size-[18px] accent-[var(--blue)]" checked={mode === m} onChange={() => setMode(m)} />
                {m === "existing" ? "Existing competitor" : "New competitor"}
              </label>
            ))}
          </fieldset>
        )}
        {(mode === "existing" || !canDiscover) && (
          <Field label="Competitor" htmlFor="fp-competitor">
            <Select id="fp-competitor" value={competitorId} onChange={(e) => { setCompetitorId(e.target.value); setJobId(null); }}>
              <option value="">Choose a competitor</option>
              {list.map((c) => <option key={c.id} value={c.id}>{c.name}{c.website ? ` · ${hostOf(c.website)}` : ""}</option>)}
            </Select>
          </Field>
        )}
      </>
    );
    return (
      <Panel>
        <PanelIntro title="Find pages to monitor">
          Start with a public website. Discovery suggests pages and explains why they were selected.
        </PanelIntro>
        {!canDiscover && (
          <Alert tone="neutral" title="Discovery is available to Owners and Admins">
            You can still add pricing pages by address for an existing competitor.
          </Alert>
        )}
        {manual || !canDiscover ? (
          <div role="group" aria-label="Add pages by address" className="grid gap-4">
            {chooser}
            {mode === "new" && canDiscover && (
              <CompetitorForm orgId={orgId} onCreated={(c) => { setCompetitorId(c.id); setMode("existing"); }} />
            )}
            {(mode === "existing" || !canDiscover) && competitorId && (
              <AddPagesForm key={competitorId} orgId={orgId} competitorId={competitorId}
                minInterval={sub.data?.effective_limits.min_interval_seconds} onAdded={onAdded} />
            )}
            {canDiscover && (
              <button type="button" className="justify-self-start text-[0.93rem] font-bold text-cobalt hover:underline" onClick={() => setManual(false)}>
                Find pages automatically instead
              </button>
            )}
          </div>
        ) : (
          <>
            <form className="grid gap-4" onSubmit={find} aria-label="Find pages">
              {chooser}
              {mode === "new" && (
                <Field label="Competitor name" htmlFor="fp-name">
                  <Input id="fp-name" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Analytics" autoComplete="organization" />
                </Field>
              )}
              {needsWebsite && (
                <Field label="Competitor website" htmlFor="fp-website" hint="The server visits the home page, its navigation and sitemap. Your browser never contacts the site.">
                  <Input id="fp-website" type="url" inputMode="url" required value={website} onChange={(e) => setWebsite(e.target.value)}
                    placeholder="https://acme.example" />
                </Field>
              )}
              {formError && <Alert tone="danger" title={formError.title}>{formError.detail}</Alert>}
              {failed && (
                <Alert tone="danger" title={failed.title}>
                  {failed.detail} <button type="button" className="font-bold underline" onClick={() => setManual(true)}>Enter addresses instead</button>
                </Alert>
              )}
              {searching && (
                <p role="status" className="flex items-center gap-2 text-[0.93rem] text-steel">
                  <Loader2 aria-hidden className="size-4 animate-spin" /> Searching {competitor?.website ? hostOf(competitor.website) : "the site"}: robots.txt, navigation and sitemap…
                </p>
              )}
              <Button type="submit" size="lg"
                disabled={searching || (mode === "existing" ? !competitorId || (needsWebsite && !website.trim()) : !name.trim() || !website.trim())}>
                {searching ? "Finding pages…" : "Find pages"}
              </Button>
            </form>
            <button type="button" className="justify-self-start text-[0.93rem] font-bold text-cobalt hover:underline" onClick={() => setManual(true)}>
              Enter page addresses instead
            </button>
          </>
        )}
        {doneHref && <Link href={doneHref} className="justify-self-start font-bold text-cobalt">Back to watchlist</Link>}
      </Panel>
    );
  }

  // ----------------------------------------------------------- select
  if (step === "select") {
    const selectable = candidates.filter((c) => c.state === "selectable");
    const note = result?.reason ? explainDiscovery(result.reason) : null;
    return (
      <Panel>
        <PanelIntro title="Select pages" icon={false}>
          {candidates.length
            ? `Suggestions for ${competitor?.name ?? "this competitor"}. Choose the pages to monitor; nothing is added until you confirm.`
            : `No pages were suggested for ${competitor?.name ?? "this competitor"}.`}
        </PanelIntro>
        {note && <Alert tone="neutral" title={note.title}>{note.detail}</Alert>}
        {candidates.length > 0 && (
          <fieldset className="grid">
            <legend className="sr-only">Suggested pages</legend>
            <div className="mb-2 flex items-center justify-between gap-3 text-[0.88rem] text-steel">
              <span role="status">{selected.size} selected</span>
              {selectable.length > 1 && (
                <button type="button" className="font-bold text-cobalt hover:underline"
                  onClick={() => setSelected(new Set(selectable.map((c) => c.key)))}>Select all pricing pages</button>
              )}
            </div>
            <ul className="overflow-hidden rounded-xl border border-line">
              {candidates.map((c) => {
                const disabled = c.state !== "selectable";
                return (
                  <li key={c.key} className="border-t border-line first:border-0">
                    <label className={cn("flex items-start gap-3 px-4 py-3.5", disabled ? "bg-mist/60" : "cursor-pointer hover:bg-mist")}>
                      <input type="checkbox" className="mt-1 size-[18px] accent-[var(--blue)]" disabled={disabled}
                        checked={selected.has(c.key)} onChange={() => toggle(c.key)} aria-describedby={`why-${c.key}`} />
                      <span className="grid min-w-0 flex-1 gap-0.5">
                        <span className="flex flex-wrap items-center gap-2 font-bold">
                          {PAGE_TYPE_LABEL[c.page_type]}
                          <span className="font-normal text-steel">{hostOf(c.url)}</span>
                        </span>
                        <span id={`why-${c.key}`} className="text-[0.84rem] text-steel">
                          {reasonText(c.reason)} · {relevance(c.score)} relevance
                          {c.state === "watched" && " · Already watched"}
                          {c.state === "unsupported" && " · Text observation only: can't be added yet"}
                        </span>
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          </fieldset>
        )}
        {candidates.some((c) => !MONITORABLE.has(c.page_type)) && (
          <p className="text-[0.84rem] text-steel">Product and release-note pages are listed for reference. Only pricing pages are extracted today.</p>
        )}
        <Field label="Check selected pages" htmlFor="fp-interval">
          <Select id="fp-interval" value={chosenInterval} onChange={(e) => setInterval(Number(e.target.value))}>
            {options.map((s) => <option key={s} value={s}>{fmtInterval(s)}</option>)}
          </Select>
        </Field>
        <div className="flex flex-wrap items-center gap-3">
          <Button size="lg" disabled={picked.length === 0} onClick={review}>Review {picked.length || ""} page{picked.length === 1 ? "" : "s"}</Button>
          <Button variant="outline" size="lg" onClick={() => { setStep("find"); setJobId(null); }}>Search again</Button>
          <button type="button" className="font-bold text-cobalt hover:underline" onClick={() => { setStep("find"); setManual(true); }}>Enter addresses instead</button>
        </div>
      </Panel>
    );
  }

  // ----------------------------------------------------------- review
  if (step === "review") {
    const p = preview.data;
    const failures = picked.filter((c) => outcomes[c.key] && !outcomes[c.key].ok);
    return (
      <Panel>
        <PanelIntro title="Review watchlist" icon={false}>
          {picked.length} page{picked.length === 1 ? "" : "s"} for {competitor?.name}, checked {fmtInterval(chosenInterval).toLowerCase()}.
        </PanelIntro>
        <ul className="overflow-hidden rounded-xl border border-line">
          {picked.map((c) => {
            const o = outcomes[c.key];
            return (
              <li key={c.key} className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3 first:border-0">
                <span className="min-w-0 flex-1 font-bold">{PAGE_TYPE_LABEL[c.page_type]} <span className="font-normal text-steel">{hostOf(c.url)}</span></span>
                {o?.ok && <span className="flex items-center gap-1.5 text-[0.88rem] text-[#08674e]"><CircleCheck aria-hidden className="size-4" /> Added</span>}
                {o && !o.ok && <span className="flex items-center gap-1.5 text-[0.88rem] text-alert"><XCircle aria-hidden className="size-4" /> {o.title}</span>}
              </li>
            );
          })}
        </ul>
        {preview.isPending && <p role="status" className="text-steel">Calculating checks…</p>}
        {preview.isError && <Alert tone="danger" title="Couldn't calculate usage">{explainError(preview.error).title}</Alert>}
        {p && (
          <div className="grid gap-3" data-testid="discovery-projection">
            <dl className="grid grid-cols-2 gap-3 rounded-xl bg-mist p-4 text-[0.92rem]">
              <div><dt className="text-steel">Projected checks per cycle</dt><dd className="text-[1.4rem] font-bold tracking-[-0.04em]">{p.proposed.projected_checks.toLocaleString()} / {(p.allowance ?? 0).toLocaleString()}</dd></div>
              <div><dt className="text-steel">Active pages</dt><dd className="text-[1.4rem] font-bold tracking-[-0.04em]">{p.pages.requested} / {p.pages.limit ?? 0}</dd></div>
            </dl>
            <p className="text-[0.88rem] text-steel">
              These pages add about {roughChecks(picked.length, chosenInterval, Math.round(p.next_cycle.days)).toLocaleString()} checks per {Math.round(p.next_cycle.days)}-day cycle. Teammates share one allowance: five people reading the same result still use one check.
            </p>
            {p.fits ? (
              <Alert tone="info" title="This fits your plan">The first check records a baseline. Changes are reported after two matching observations.</Alert>
            ) : (
              <Alert tone="warning" title="This doesn't fit your plan">
                {!p.pages.fits && <p>Needs {p.pages.requested} active pages; your limit is {p.pages.limit ?? 0}.</p>}
                {p.shortfall > 0 && <p>Short by {p.shortfall.toLocaleString()} checks per cycle. Choose a longer interval or fewer pages.</p>}
                {p.interval_violations.length > 0 && <p>Your plan&apos;s fastest schedule is {fmtInterval(p.interval_violations[0].minimum).toLowerCase()}.</p>}
              </Alert>
            )}
          </div>
        )}
        {failures.length > 0 && (
          <Alert tone="danger" title={`${failures.length} page${failures.length === 1 ? "" : "s"} couldn't be added`}>
            {outcomes[failures[0].key] && !outcomes[failures[0].key].ok && (outcomes[failures[0].key] as { detail: string }).detail}
          </Alert>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Button size="lg" onClick={confirm} disabled={creating || !p || !p.fits}>
            {creating ? "Adding pages…" : failures.length ? "Retry failed pages" : "Confirm and start monitoring"}
          </Button>
          <Button variant="outline" size="lg" disabled={creating} onClick={() => setStep("select")}>Back</Button>
        </div>
        {sub.data && <p className="text-[0.84rem] text-steel">Cycle resets {fmtDate(sub.data.next_reset)}. You can pause or archive any page later.</p>}
      </Panel>
    );
  }

  // ------------------------------------------------------------- done
  const added = picked.map((c) => outcomes[c.key]).filter((o): o is Extract<Outcome, { ok: true }> => !!o?.ok);
  return (
    <Panel>
      <PanelIntro title="First observation pending" icon={false}>
        {added.length} page{added.length === 1 ? " is" : "s are"} on your watchlist. The first successful check records a baseline; no change is reported before then.
      </PanelIntro>
      <ul className="overflow-hidden rounded-xl border border-line">
        {added.map(({ watch }) => (
          <li key={watch.id} className="flex flex-wrap items-center gap-3 border-t border-line px-4 py-3 first:border-0">
            <span className="min-w-0 flex-1 break-all">{hostOf(watch.url)}</span>
            <StatusBadge status={watch.status} />
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-3">
        <Button asChild size="lg"><Link href={doneHref ?? `/orgs/${orgId}/watchlist`}>Go to watchlist</Link></Button>
        <Button variant="outline" size="lg" onClick={reset}>Find pages for another competitor</Button>
      </div>
    </Panel>
  );
}


