"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ErrorBlock, LoadingBlock } from "@/components/query-state";
import { AuthHeading } from "@/components/auth/auth-heading";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { api, ApiError, unwrap } from "@/lib/api/client";
import { keys, useMe } from "@/lib/queries";

function Accept() {
  const token = useSearchParams().get("token");
  const router = useRouter();
  const qc = useQueryClient();
  const me = useMe();
  const accept = useMutation({
    mutationFn: (t: string) => unwrap(api.POST("/v1/invites/accept", { body: { token: t } })),
    meta: { silent: true },
    onSuccess: async (out) => {
      await qc.invalidateQueries({ queryKey: keys.me });
      router.replace(`/orgs/${out.org_id}/analyze`);
    },
  });
  const here = `/invites/accept?token=${encodeURIComponent(token ?? "")}`;
  const signedOut = me.error instanceof ApiError && me.error.status === 401;

  return (
    <div className="grid gap-5">
      <AuthHeading title="Join a workspace">Accept the invitation to start working with your team.</AuthHeading>
      {!token && <Alert tone="danger" title="This invite link is incomplete" />}
      {me.isPending && <LoadingBlock rows={1} />}
      {signedOut && (
        <>
          <p>Sign in with the email address the invite was sent to.</p>
          <Button asChild size="hero"><Link href={`/login?next=${encodeURIComponent(here)}`}>Sign in to accept</Link></Button>
        </>
      )}
      {me.data && token && (
        <>
          <p>Signed in as <strong>{me.data.email}</strong>.</p>
          {accept.isError && <ErrorBlock error={accept.error} />}
          <Button size="hero" onClick={() => accept.mutate(token)} disabled={accept.isPending}>
            {accept.isPending ? "Joining…" : "Accept invite"}
          </Button>
        </>
      )}
    </div>
  );
}

export default function AcceptInvitePage() {
  return <React.Suspense><Accept /></React.Suspense>;
}
