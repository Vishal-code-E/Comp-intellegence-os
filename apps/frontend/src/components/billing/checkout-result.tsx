"use client";
import Link from "next/link";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { checkoutHref } from "@/lib/checkout";
import { useBillingRefresh, useConfirmCheckout } from "@/lib/queries";
import { Alert } from "../ui/alert";
import { Button } from "../ui/button";

type Status = Schemas["CheckoutStatusOut"]["status"];

const TRIES = 10;
const EVERY_MS = 3000;

/** Shown when the browser comes back from Stripe. Anyone can type the return
 * address, so it only starts the question: the server asks Stripe whether the
 * payment happened, and until it says so nothing here claims it did. */
export function CheckoutResult({ orgId, planName, everyMs = EVERY_MS }: { orgId: string; planName: string; everyMs?: number }) {
  const { mutateAsync } = useConfirmCheckout(orgId);
  const refresh = React.useEffectEvent(useBillingRefresh(orgId));
  const [status, setStatus] = React.useState<Status | "checking" | "unknown">("checking");
  const [round, setRound] = React.useState(0);

  React.useEffect(() => {
    let stopped = false;
    let timer: number | undefined;
    const ask = async (attempt: number) => {
      let answer: Status | "unknown";
      try {
        answer = (await mutateAsync()).status;
      } catch {
        answer = "unknown"; // offline, rate limited or Stripe down: keep trying, promise nothing
      }
      if (stopped) return;
      if (answer === "complete") refresh();
      const settled = answer !== "processing" && answer !== "unknown";
      if (settled || attempt >= TRIES) setStatus(answer);
      else timer = window.setTimeout(() => ask(attempt + 1), everyMs);
    };
    ask(1);
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [mutateAsync, everyMs, round]);

  switch (status) {
    case "checking":
      return <Alert tone="info" title="Confirming your payment with Stripe…">This usually takes a few seconds. You can leave this page; nothing will be lost.</Alert>;
    case "complete":
      return <Alert tone="info" title={`Payment confirmed. You're on the ${planName} plan`}>Invoices and receipts are under Manage billing.</Alert>;
    case "open":
    case "expired":
    case "none":
      return (
        <Alert tone="neutral" title="No payment was made">
          Nothing was charged and your plan hasn&apos;t changed. <Link href={checkoutHref(orgId)} className="font-bold underline">Go to checkout</Link>
        </Alert>
      );
    default:
      return (
        <Alert tone="warning" title="We couldn't confirm the payment yet">
          <p>Please don&apos;t pay again. If the payment went through, your plan updates by itself within the hour.</p>
          <Button variant="outline" size="sm" className="mt-2" onClick={() => { setStatus("checking"); setRound((n) => n + 1); }}>Check again</Button>
        </Alert>
      );
  }
}
