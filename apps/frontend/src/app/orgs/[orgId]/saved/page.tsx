"use client";
import Link from "next/link";
import { EmptyBlock, QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { ChangeList } from "@/components/signals/parts";
import { useSaved, useSavedIds } from "@/lib/queries";

export default function SavedPage() {
  const { orgId } = useOrgCtx();
  const saved = useSaved(orgId);
  const ids = useSavedIds(orgId);
  return (
    <>
      <PageHeader title="Saved" description="Changes you bookmarked in this workspace. Only you see your saved list." />
      <QueryState query={saved} loadingLabel="Loading saved changes" isEmpty={(d) => d.length === 0}
        empty={
          <EmptyBlock title="Nothing saved yet">
            Use the bookmark on any change in the <Link href={`/orgs/${orgId}/feed`} className="font-bold text-cobalt">change feed</Link> to keep it here.
          </EmptyBlock>
        }>
        {(list) => {
          // Unsaving updates the ID set at once; the row leaves on the next refresh.
          const shown = ids.data ? list.filter((e) => ids.data.has(e.id)) : list;
          return (
            <div className="overflow-hidden rounded-2xl border border-line bg-white [&_ul>li:first-child>div]:border-t-0">
              <ChangeList events={shown} orgId={orgId} savedIds={ids.data} withPrice label="Saved changes"
                hrefFor={(e) => `/orgs/${orgId}/feed/${e.id}`} empty="Nothing saved." />
            </div>
          );
        }}
      </QueryState>
    </>
  );
}
