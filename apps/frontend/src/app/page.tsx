"use client";
import { useRouter } from "next/navigation";
import * as React from "react";
import { LoadingBlock } from "@/components/query-state";
import { SignedIn } from "@/components/shell/signed-in";
import type { Schemas } from "@/lib/api/client";
import { lastOrg } from "@/lib/nav";

function Route({ me }: { me: Schemas["MeOut"] }) {
  const router = useRouter();
  React.useEffect(() => {
    const ids = me.memberships.map((m) => m.org_id);
    const preferred = lastOrg();
    const target = preferred && ids.includes(preferred) ? preferred : ids[0];
    router.replace(target ? `/orgs/${target}/watchlist` : "/onboarding");
  }, [me, router]);
  return <main id="main" className="mx-auto max-w-7xl p-6"><LoadingBlock label="Opening your workspace" /></main>;
}

export default function Home() {
  return <SignedIn>{(me) => <Route me={me} />}</SignedIn>;
}
