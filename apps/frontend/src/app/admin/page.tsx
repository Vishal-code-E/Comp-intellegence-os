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

type Pending = { source: Source; action: "pause" | "resume" } | null;

const DIALOG = {
  pause: { title: "Pause collection from this source?", submit: "Pause source", variant: "destructive" as const,
    description: "Every customer watch on it stops being checked and shows as paused. The reason is recorded in the audit log.",
    hint: "At least 3 characters. Customers see it as the pause reason." },
  resume: { title: "Resume collection from this source?", submit: "Resume source", variant: "default" as const,
    description: "Watches on it are checked again on their schedules. The reason is recorded in the audit log.",
    hint: "At least 3 characters. Recorded in the audit log." },
};

function SourceDialog({ pending, onClose }: { pending: Pending; onClose: () => void }) {
  const pause = usePauseSource();
  const resume = useResumeSource();
  const mutation = pending?.action === "resume" ? resume : pause;
  const [reason, setReason] = React.useState("");
  const error = mutation.error ? explainError(mutation.error) : null;
  React.useEffect(() => { if (!pending) { setReason(""); pause.reset(); resume.reset(); } }, [pending]); // eslint-disable-line react-hooks/exhaustive-deps
  const d = DIALOG[pending?.action ?? "pause"];
  return (
    <Dialog open={!!pending} onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={d.title} description={d.description}>
        {pending && (
          <form className="grid gap-3" onSubmit={(e) => {
            e.preventDefault();
            mutation.mutate({ sourceId: pending.source.source_id, reason: reason.trim() }, { onSuccess: onClose });
          }}>
            <p className="break-all text-sm font-medium">{pending.source.canonical_url}</p>
            <p className="text-sm">{pending.source.active_watches} active watches in {pending.source.orgs_served} organizations.</p>
            <Field label="Reason" htmlFor="source-reason" hint={d.hint}>
              <Input id="source-reason" required minLength={3} maxLength={500} value={reason} aria-describedby="source-reason-hint"
                onChange={(e) => setReason(e.target.value)} />
            </Field>
            {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
            <div className="flex justify-end gap-2">
              <DialogClose asChild><Button type="button" variant="outline">Cancel</Button></DialogClose>
              <Button type="submit" variant={d.variant} disabled={reason.trim().length < 3 || mutation.isPending}>{d.submit}</Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

function marginText(pct: number | null | undefined): string {
  return pct === null || pct === undefined ? "no revenue" : `${pct.toFixed(1)}%`;
}

function Console() {
  const [days, setDays] = React.useState(30);
  const data = useAdminConsole(days, true);
  const [pending, setPending] = React.useState<Pending>(null);

  return (
    <main id="main" className="mx-auto max-w-7xl px-4 py-6">
      <PageHeader title="Operator cost console" description="Platform staff only. Costs are estimates from the resource ledger; revenue is what customers paid through Stripe."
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
                <Stat label="Revenue" value={fmtUsd(c.totals.revenue_usd)} note={`Paid invoices, tax excluded${c.totals.non_usd_invoices ? ` · ${c.totals.non_usd_invoices} non-USD left out` : ""}`} />
                <Stat label="Gross margin" value={marginText(c.totals.gross_margin_pct)} note={`${fmtUsd(c.totals.gross_margin_usd)} after allocated collection cost (no fees or support)`} />
                <Stat label="Browser render cost" value={fmtUsd(c.totals.render_cost_usd)} note="Included in collection cost" />
              </dl>
            </section>

            <section aria-labelledby="alerts-title" className="grid gap-2">
              <h2 id="alerts-title" className="text-lg font-semibold">Cost alerts</h2>
              {c.cost_alerts.length === 0 ? (
                <p className="text-sm text-muted-foreground">No organization costs more than {c.cost_alert_share_pct}% of its monthly price this cycle.</p>
              ) : (
                <Alert tone="warning" title={`${c.cost_alerts.length} organization(s) above ${c.cost_alert_share_pct}% of their monthly price`}>
                  <ul className="list-disc pl-5">
                    {c.cost_alerts.map((a) => (
                      <li key={a.org_id} data-testid="cost-alert">
                        <strong>{a.org_name}</strong> ({a.plan_code}): {fmtUsd(a.cycle_cost_usd)} this cycle, {fmtPercent(a.share)} of {fmtUsd(a.monthly_price_usd)}
                      </li>
                    ))}
                  </ul>
                </Alert>
              )}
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
                  <THead><tr><Th>Source</Th><Th>Policy</Th><Th>Runs</Th><Th>Render</Th><Th>Retry</Th><Th>Cost</Th><Th>Render cost</Th><Th>Saved</Th><Th>Watches</Th><Th>Action</Th></tr></THead>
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
                        <Td className="tabular-nums">{fmtUsd(s.render_cost_usd)}</Td>
                        <Td className="tabular-nums">{fmtUsd(s.shared_savings_usd)}</Td>
                        <Td className="tabular-nums">{s.active_watches} / {s.orgs_served} orgs</Td>
                        <Td>
                          {s.policy_status === "approved" ? (
                            <Button size="sm" variant="outline" onClick={() => setPending({ source: s, action: "pause" })} aria-label={`Pause ${s.canonical_url}`}><Pause aria-hidden /> Pause</Button>
                          ) : s.policy_status === "paused" ? (
                            <Button size="sm" variant="outline" onClick={() => setPending({ source: s, action: "resume" })}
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
                  <THead><tr><Th>Organization</Th><Th>Plan</Th><Th>Revenue</Th><Th>Cost</Th><Th>Render cost</Th><Th>Margin</Th><Th>This cycle</Th><Th>Runs / checks</Th></tr></THead>
                  <TBody>{c.orgs.map((o) => (
                    <tr key={o.org_id} data-testid="org-row">
                      <Td className="font-medium">{o.org_name}{o.cost_alert && <> <Badge tone="warning">cost alert</Badge></>}</Td>
                      <Td>{o.plan_code ?? "—"}</Td>
                      <Td className="tabular-nums">{fmtUsd(o.revenue_usd)}</Td>
                      <Td className="tabular-nums">{fmtUsd(o.allocated_usd)}</Td>
                      <Td className="tabular-nums">{fmtUsd(o.render_cost_usd)}</Td>
                      <Td className="tabular-nums">{fmtUsd(o.gross_margin_usd)} <span className="text-xs text-muted-foreground">({marginText(o.gross_margin_pct)})</span></Td>
                      <Td className="tabular-nums">{fmtUsd(o.cycle_cost_usd)}{o.monthly_price_usd && <span className="text-xs text-muted-foreground"> of {fmtUsd(o.monthly_price_usd)}{o.cycle_cost_share !== null && o.cycle_cost_share !== undefined ? ` (${fmtPercent(o.cycle_cost_share)})` : ""}</span>}</Td>
                      <Td className="tabular-nums">{o.runs_served} / {o.checks_committed}</Td>
                    </tr>
                  ))}</TBody>
                </Table>
              )}
            </section>

            <section aria-labelledby="plans-title" className="grid gap-2">
              <h2 id="plans-title" className="text-lg font-semibold">Cost by plan</h2>
              {c.plans.length === 0 ? <EmptyBlock title="No plan usage in this window" /> : (
                <Table caption="Cost by plan">
                  <THead><tr><Th>Plan</Th><Th>Organizations</Th><Th>Revenue</Th><Th>Cost</Th><Th>Render cost</Th><Th>Margin</Th></tr></THead>
                  <TBody>{c.plans.map((p) => (
                    <tr key={p.plan_code}><Td className="font-medium">{p.plan_name}</Td><Td className="tabular-nums">{p.orgs}</Td>
                      <Td className="tabular-nums">{fmtUsd(p.revenue_usd)}</Td><Td className="tabular-nums">{fmtUsd(p.allocated_usd)}</Td>
                      <Td className="tabular-nums">{fmtUsd(p.render_cost_usd)}</Td>
                      <Td className="tabular-nums">{fmtUsd(p.gross_margin_usd)} <span className="text-xs text-muted-foreground">({marginText(p.gross_margin_pct)})</span></Td></tr>
                  ))}</TBody>
                </Table>
              )}
            </section>
            <p className="text-xs text-muted-foreground">Generated {fmtDateTime(c.generated_at)}</p>
          </div>
        );
      })()}
      <SourceDialog pending={pending} onClose={() => setPending(null)} />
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
