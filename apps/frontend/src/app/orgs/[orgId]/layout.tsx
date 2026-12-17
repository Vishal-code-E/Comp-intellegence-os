"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import * as React from "react";
import { EmptyBlock } from "@/components/query-state";
import { AppHeader } from "@/components/shell/header";
import { OrgProvider } from "@/components/shell/org-context";
import { OrgNav } from "@/components/shell/org-nav";
import { SignedIn } from "@/components/shell/signed-in";
import { OrgBillingBanner } from "@/components/usage/billing-banner";
import { Alert } from "@/components/ui/alert";
import { rememberOrg } from "@/lib/nav";

export default function OrgLayout({ children }: { children: React.ReactNode }) {
  const { orgId } = useParams<{ orgId: string }>();
  React.useEffect(() => rememberOrg(orgId), [orgId]);
  return (
    <SignedIn>
      {(me) => {
        // The membership list comes from the API session; the URL's org ID is
        // only a selector and the API re-checks membership on every call.
        const m = me.memberships.find((x) => x.org_id === orgId);
        return (
          <>
            <AppHeader me={me} orgId={orgId} />
            <div className="mx-auto grid max-w-7xl gap-6 px-4 py-6 md:grid-cols-[13rem_1fr]">
              {m ? (
                <OrgProvider value={{ orgId, orgName: m.org_name, role: m.role, readOnly: m.status === "suspended" }}>
                  <OrgNav orgId={orgId} />
                  <main id="main" className="min-w-0">
                    {m.status === "suspended" && (
                      <Alert tone="warning" title="Your membership is suspended" className="mb-4">
                        After a plan change your seat was suspended. You can read during the grace period; ask an owner to reactivate you.
                      </Alert>
                    )}
                    <OrgBillingBanner orgId={orgId} role={m.role} readOnly={m.status === "suspended"} />
                    {children}
                  </main>
                </OrgProvider>
              ) : (
                <main id="main" className="md:col-span-2">
                  <EmptyBlock title="Workspace not found">
                    It doesn&apos;t exist or you&apos;re not a member. <Link className="text-primary underline" href="/">Go to your workspaces</Link>
                  </EmptyBlock>
                </main>
              )}
            </div>
          </>
        );
      }}
    </SignedIn>
  );
}
