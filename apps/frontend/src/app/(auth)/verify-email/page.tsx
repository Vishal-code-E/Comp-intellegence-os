"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { useMutation } from "@tanstack/react-query";
import { ErrorBlock, LoadingBlock } from "@/components/query-state";
import { AuthHeading } from "@/components/auth/auth-heading";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api/client";

function Verify() {
  const token = useSearchParams().get("token");
  const verify = useMutation({
    mutationFn: (t: string) => unwrap(api.POST("/v1/auth/verify-email", { body: { token: t } })),
    meta: { silent: true },
  });
  const started = React.useRef(false);
  React.useEffect(() => {
    if (token && !started.current) {
      started.current = true;
      verify.mutate(token);
    }
  }, [token, verify]);

  return (
    <div className="grid gap-5">
      <AuthHeading title="Verify your email" />
      {!token && <Alert tone="danger" title="This link is incomplete">Open the full link from the email.</Alert>}
      {verify.isPending && <LoadingBlock label="Verifying" rows={1} />}
      {verify.isError && <ErrorBlock error={verify.error} />}
      {verify.isSuccess && (
        <>
          <Alert tone="info" title="Your email is verified" />
          <Button asChild size="hero"><Link href="/login?verified=1">Sign in</Link></Button>
        </>
      )}
    </div>
  );
}

export default function VerifyEmailPage() {
  return <React.Suspense><Verify /></React.Suspense>;
}
