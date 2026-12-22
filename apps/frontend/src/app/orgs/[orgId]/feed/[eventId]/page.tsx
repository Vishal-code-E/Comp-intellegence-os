"use client";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { ObservationPair, SourceEvidence } from "@/components/signals/evidence";
import { CompanyTile, SaveToggle, TypeTag } from "@/components/signals/parts";
import { Badge } from "@/components/ui/badge";
import { eventTitle, hostOf, pageItem, planName } from "@/lib/events";
import { fmtDate } from "@/lib/format";
import { useEvent, useSavedIds } from "@/lib/queries";

export default function EventDetailPage() {
  const { orgId } = useOrgCtx();
  const { eventId } = useParams<{ eventId: string }>();
  const event = useEvent(orgId, eventId);
  const saved = useSavedIds(orgId);
  return (
    <>
      <Link href={`/orgs/${orgId}/feed`} className="inline-flex items-center gap-1.5 justify-self-start font-bold text-cobalt">
        <ArrowLeft aria-hidden className="size-4" /> Change feed
      </Link>
      <QueryState query={event} loadingLabel="Loading event">
        {(ev) => {
          const plan = ev.after.field?.plan_name ?? ev.before.field?.plan_name;
          const title = eventTitle(ev, plan);
          return (
            <>
              <PageHeader
                title={title}
                eyebrow={<span className="flex items-center gap-2.5"><CompanyTile name={ev.competitor_name} /><TypeTag type={ev.event_type} /></span>}
                description={<>{ev.competitor_name} · {pageItem(ev) ? hostOf(ev.source_url) : planName(ev.field_key, plan)} · confirmed {fmtDate(ev.confirmed_at)}</>}
                actions={
                  <>
                    <SaveToggle orgId={orgId} eventId={ev.id} saved={saved.data?.has(ev.id) ?? false} label={title} withText
                      className="border border-line bg-card px-3 py-2" />
                    <Badge tone="success">Confirmed</Badge>
                  </>
                }
              />
              <ObservationPair ev={ev} />
              <SourceEvidence ev={ev} />
              <p className="text-[0.84rem] text-steel">
                Captured page text is shown as plain text. Evidence snapshots stay available after a page is archived.
              </p>
            </>
          );
        }}
      </QueryState>
    </>
  );
}
