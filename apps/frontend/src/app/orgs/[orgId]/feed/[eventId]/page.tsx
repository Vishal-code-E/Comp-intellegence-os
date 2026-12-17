"use client";
import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { EVENT_LABEL, EVENT_TONE, confidenceLabel, planName } from "@/components/feed/labels";
import { QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Schemas } from "@/lib/api/client";
import { fmtDateTime, fmtMoneyMinor } from "@/lib/format";
import { useEvent } from "@/lib/queries";

function Side({ label, side }: { label: string; side: Schemas["EvidenceSide"] }) {
  const f = side.field;
  return (
    <Card>
      <CardHeader><CardTitle as="h2">{label}</CardTitle></CardHeader>
      <CardContent>
        <dl className="grid grid-cols-[9rem_1fr] gap-x-3 gap-y-2 text-sm">
          <dt className="text-muted-foreground">Value</dt>
          <dd className="font-medium">{f ? (f.amount_minor !== null ? `${fmtMoneyMinor(f.amount_minor, f.currency ?? "USD")}${f.billing_period && f.billing_period !== "unknown" ? ` / ${f.billing_period}` : ""}` : f.raw_value) : "Not on the page"}</dd>
          {f && <><dt className="text-muted-foreground">As shown</dt><dd>&ldquo;{f.raw_value}&rdquo;</dd></>}
          <dt className="text-muted-foreground">Observed</dt><dd>{fmtDateTime(side.captured_at)}</dd>
          {f && <><dt className="text-muted-foreground">Confidence</dt><dd>{confidenceLabel(f.confidence)} ({f.method})</dd></>}
          {f?.evidence_location && <><dt className="text-muted-foreground">Location on page</dt><dd className="break-all font-mono text-xs">{f.evidence_location}</dd></>}
          {side.evidence_ref && <><dt className="text-muted-foreground">Evidence snapshot</dt><dd className="break-all font-mono text-xs">{side.evidence_ref}</dd></>}
          <dt className="text-muted-foreground">Parser</dt><dd className="font-mono text-xs">{side.parser_version}</dd>
        </dl>
      </CardContent>
    </Card>
  );
}

export default function EventDetailPage() {
  const { orgId } = useOrgCtx();
  const { eventId } = useParams<{ eventId: string }>();
  const event = useEvent(orgId, eventId);
  return (
    <>
      <Link href={`/orgs/${orgId}/feed`} className="mb-4 inline-flex items-center gap-1 text-sm text-primary underline-offset-4 hover:underline">
        <ArrowLeft className="size-4" aria-hidden /> Back to feed
      </Link>
      <QueryState query={event} loadingLabel="Loading event">
        {(ev) => (
          <>
            <PageHeader title={`${ev.competitor_name}: ${EVENT_LABEL[ev.event_type]}`}
              description={<>Plan {planName(ev.field_key)} · confirmed {fmtDateTime(ev.confirmed_at)} after {ev.confirmations} checks · first seen {fmtDateTime(ev.first_seen_at)}</>} />
            <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
              <Badge tone={EVENT_TONE[ev.event_type]}>{EVENT_LABEL[ev.event_type]}</Badge>
              <Badge tone="neutral">{confidenceLabel(ev.confidence)}</Badge>
              <a href={ev.source_url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 break-all text-primary underline-offset-4 hover:underline">
                Evidence URL: {ev.source_url} <ExternalLink className="size-3.5" aria-hidden />
              </a>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <Side label="Before" side={ev.before} />
              <Side label="After" side={ev.after} />
            </div>
          </>
        )}
      </QueryState>
    </>
  );
}
