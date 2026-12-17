"use client";
import { Pause, Play } from "lucide-react";
import * as React from "react";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/query-state";
import { AppHeader } from "@/components/shell/header";
import { PageHeader } from "@/components/shell/page-header";
import { SignedIn } from "@/components/shell/signed-in";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/input";
import { Table, TBody, Td, Th, THead } from "@/components/ui/table";
import type { Schemas } from "@/lib/api/client";
import { explainError } from "@/lib/explain";
import { fmtDateTime, fmtDuration, fmtPercent, fmtRelative, fmtUsd } from "@/lib/format";
import { useAdminConsole, usePauseSource, useResumeSource } from "@/lib/queries";

type Source = Schemas["SourceCostRow"];

function Stat({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) {
  return (
    <Card className="grid gap-1 p-4">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-xl font-semibold tabular-nums">{value}</dd>
      {note && <dd className="text-xs text-muted-foreground">{note}</dd>}
    </Card>
  );
}

function PauseDialog({ source, onClose }: { source: Source | null; onClose: () => void }) {
  const pause = usePauseSource();
  const [reason, setReason] = React.useState("");
  const error = pause.error ? explainError(pause.error) : null;
  React.useEffect(() => { if (!source) { setReason(""); pause.reset(); } }, [source]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Dialog open={!!source} onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="Pause collection from this source?"
        description="Every customer watch on it stops being checked and shows as paused. The reason is recorded in the audit log.">
        {source && (
          <form className="grid gap-3" onSubmit={(e) => {
            e.preventDefault();
            pause.mutate({ sourceId: source.source_id, reason: reason.trim() }, { onSuccess: onClose });
          }}>
            <p className="break-all text-sm font-medium">{source.canonical_url}</p>
            <p className="text-sm">{source.active_watches} active watches in {source.orgs_served} organizations.</p>
            <Field label="Reason" htmlFor="pause-reason" hint="At least 3 characters. Customers see it as the pause reason.">
              <Input id="pause-reason" required minLength={3} maxLength={500} value={reason} aria-describedby="pause-reason-hint"
                onChange={(e) => setReason(e.target.value)} />
            </Field>
            {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
            <div className="flex justify-end gap-2">
              <DialogClose asChild><Button type="button" variant="outline">Cancel</Button></DialogClose>
              <Button type="submit" variant="destructive" disabled={reason.trim().length < 3 || pause.isPending}>Pause source</Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Console() {
  const [days, setDays] = React.useState(30);
  const data = useAdminConsole(days, true);
  const resume = useResumeSource();
  const [pausing, setPausing] = React.useState<Source | null>(null);

  return (
    <main id="main" className="mx-auto max-w-7xl px-4 py-6">
      <PageHeader title="Operator cost console" description="Platform staff only. Costs are estimates from the resource ledger."
        actions={
          <div className="w-40"><Field label="Window" htmlFor="window">
            <Select id="window" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {[1, 7, 30, 90].map((d) => <option key={d} value={d}>Last {d} day{d === 1 ? "" : "s"}</option>)}
            </Select>
          </Field></div>
        } />
      {data.isPending ? <LoadingBlock label="Loading console" /> : data.isError ? (
        <ErrorBlock error={data.error} onRetry={() => data.refetch()} />
      ) : (() => {
        const c = data.data;
        const q = c.queue;
        return (
          <div className="grid gap-8">
            <section aria-labelledby="totals-title">
              <h2 id="totals-title" className="mb-3 text-lg font-semibold">Totals</h2>
              <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <Stat label="Collection cost" value={fmtUsd(c.totals.cost_usd)} note={`${fmtUsd(c.totals.allocated_usd)} allocated · ${fmtUsd(c.totals.unallocated_usd)} unallocated`} />
                <Stat label="Shared-fetch savings" value={fmtUsd(c.totals.shared_savings_usd)} note="Cost avoided by serving several organizations from one fetch" />
                <Stat label="Render ratio" value={fmtPercent(c.totals.render_ratio)} note="Runs that needed a browser" />
                <Stat label="Retry rate" value={fmtPercent(c.totals.retry_rate)} note={`${c.totals.runs} runs · ${c.totals.failed_runs} failed · ${c.totals.deliveries} deliveries`} />
              </dl>
            </section>

            <section aria-labelledby="queue-title">
              <h2 id="queue-title" className="mb-3 text-lg font-semibold">Queue health</h2>
              {(q.overdue > 0 || q.stuck_reservations > 0) && (
                <Alert tone="warning" title="Work is falling behind" className="mb-3">
                  {q.overdue > 0 && <>{q.overdue} watches are overdue by more than {fmtDuration(q.grace_seconds)}. </>}
                  {q.stuck_reservations > 0 && <>{q.stuck_reservations} quota reservations look stuck.</>}
                </Alert>
              )}
              <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <Stat label="Due now" value={q.due_now} />
                <Stat label="Overdue" value={q.overdue} note={q.oldest_overdue_seconds !== null ? `Oldest ${fmtDuration(q.oldest_overdue_seconds)}` : undefined} />
                <Stat label="Open reservations" value={q.reservations_open} note={`${q.stuck_reservations} stuck${q.oldest_reservation_seconds !== null ? ` · oldest ${fmtDuration(q.oldest_reservation_seconds)}` : ""}`} />
                <Stat label="Leased runs / outbox" value={`${q.leased_runs} / ${q.outbox_pending}`} note={q.oldest_outbox_seconds !== null ? `Oldest message ${fmtDuration(q.oldest_outbox_seconds)}` : undefined} />
              </dl>
            </section>

            <section aria-labelledby="sources-title" className="grid gap-2">
              <h2 id="sources-title" className="text-lg font-semibold">Cost by source</h2>
              {c.sources.length === 0 ? <EmptyBlock title="No sources yet" /> : (
                <Table caption="Cost by source">
                  <THead><tr><Th>Source</Th><Th>Policy</Th><Th>Runs</Th><Th>Render</Th><Th>Retry</Th><Th>Cost</Th><Th>Saved</Th><Th>Watches</Th><Th>Action</Th></tr></THead>
                  <TBody>
                    {c.sources.map((s) => (
                      <tr key={s.source_id} data-testid="source-row">
                        <Td><div className="max-w-72 break-all font-medium">{s.canonical_url}</div>
                          <div className="text-xs text-muted-foreground">health {s.health_status} · last success {fmtRelative(s.last_success_at)}</div></Td>
                        <Td><Badge tone={s.policy_status === "approved" ? "success" : s.policy_status === "paused" ? "warning" : "danger"}>{s.policy_status}</Badge>
                          {s.policy_reason && <p className="mt-1 max-w-48 text-xs text-muted-foreground">{s.policy_reason}</p>}</Td>
                        <Td className="tabular-nums">{s.runs}{s.failed_runs > 0 && <span className="text-xs text-muted-foreground"> ({s.failed_runs} failed)</span>}</Td>
                        <Td className="tabular-nums">{fmtPercent(s.render_ratio)}</Td>
                        <Td className="tabular-nums">{fmtPercent(s.retry_rate)}</Td>
                        <Td className="tabular-nums">{fmtUsd(s.cost_usd)}</Td>
                        <Td className="tabular-nums">{fmtUsd(s.shared_savings_usd)}</Td>
                        <Td className="tabular-nums">{s.active_watches} / {s.orgs_served} orgs</Td>
                        <Td>
                          {s.policy_status === "approved" ? (
                            <Button size="sm" variant="outline" onClick={() => setPausing(s)} aria-label={`Pause ${s.canonical_url}`}><Pause aria-hidden /> Pause</Button>
                          ) : s.policy_status === "paused" ? (
                            <Button size="sm" variant="outline" disabled={resume.isPending} onClick={() => resume.mutate(s.source_id)}
                              aria-label={`Resume ${s.canonical_url}`}><Play aria-hidden /> Resume</Button>
                          ) : <span className="text-xs text-muted-foreground">Policy decision</span>}
                        </Td>
                      </tr>
                    ))}
                  </TBody>
                </Table>
              )}
            </section>

            <section aria-labelledby="orgs-title" className="grid gap-2">
              <h2 id="orgs-title" className="text-lg font-semibold">Cost by organization</h2>
              {c.orgs.length === 0 ? <EmptyBlock title="No organization usage in this window" /> : (
                <Table caption="Cost by organization">
                  <THead><tr><Th>Organization</Th><Th>Allocated cost</Th><Th>Runs served</Th><Th>Checks used</Th></tr></THead>
                  <TBody>{c.orgs.map((o) => (
                    <tr key={o.org_id}><Td className="font-medium">{o.org_name}</Td><Td className="tabular-nums">{fmtUsd(o.allocated_usd)}</Td>
                      <Td className="tabular-nums">{o.runs_served}</Td><Td className="tabular-nums">{o.checks_committed}</Td></tr>
                  ))}</TBody>
                </Table>
              )}
            </section>
            <p className="text-xs text-muted-foreground">Generated {fmtDateTime(c.generated_at)}</p>
          </div>
        );
      })()}
      <PauseDialog source={pausing} onClose={() => setPausing(null)} />
    </main>
  );
}

export default function AdminPage() {
  return (
    <SignedIn>
      {(me) => (
        <>
          <AppHeader me={me} />
          {me.is_staff ? <Console /> : (
            <main id="main" className="mx-auto max-w-3xl px-4 py-10">
              <EmptyBlock title="Operators only">This console is for platform staff. Your account doesn&apos;t have access.</EmptyBlock>
            </main>
          )}
        </>
      )}
    </SignedIn>
  );
}
