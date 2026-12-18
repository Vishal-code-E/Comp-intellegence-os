"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import * as React from "react";
import { EmptyBlock } from "@/components/query-state";
import { OrgProvider } from "@/components/shell/org-context";
import { OrgShell } from "@/components/shell/org-shell";
import { SignedIn } from "@/components/shell/signed-in";
import { OrgBillingBanner } from "@/components/usage/billing-banner";
import { Alert } from "@/components/ui/alert";
import { rememberOrg } from "@/lib/nav";

export default function OrgLayout({ children }: { children: React.ReactNode }) {
  const { orgId } = useParams<{ orgId: string }>();
  return (
    <SignedIn>
      {(me) => {
        // The membership list comes from the API session; the URL's org ID is
        // only a selector and the API re-checks membership on every call.
        const m = me.memberships.find((x) => x.org_id === orgId);
        if (!m) {
          return (
            <main id="main" className="grid min-h-svh place-items-center bg-mist p-6">
              <div className="w-[min(520px,100%)]">
                <EmptyBlock title="Workspace not found">
                  It doesn&apos;t exist or you&apos;re not a member. <Link className="font-bold text-cobalt underline" href="/app">Go to your workspaces</Link>
                </EmptyBlock>
              </div>
            </main>
          );
        }
        const readOnly = m.status === "suspended";
        return (
          <OrgProvider value={{ orgId, orgName: m.org_name, role: m.role, readOnly }}>
            <Remember orgId={orgId} />
            <OrgShell me={me} orgId={orgId} membership={m}>
              {readOnly && (
                <Alert tone="warning" title="Your membership is suspended" className="sm-no-print">
                  After a plan change your seat was suspended. You can read during the grace period; ask an owner to reactivate you.
                </Alert>
              )}
              <OrgBillingBanner orgId={orgId} role={m.role} readOnly={readOnly} />
              {children}
            </OrgShell>
          </OrgProvider>
        );
      }}
    </SignedIn>
  );
}

function Remember({ orgId }: { orgId: string }) {
  React.useEffect(() => rememberOrg(orgId), [orgId]);
  return null;
}
