import type { Metadata } from "next";
import { LegalPage, SupportEmail } from "@/components/marketing/legal-page";
import { LEGAL_READY } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Refund Policy", description: "Cancellations and refunds for compeior subscriptions.", robots: { index: LEGAL_READY },
};

export default function RefundsPage() {
  return (
    <LegalPage title="Refund and Cancellation Policy"
      intro="You can try compeior free before you pay, and cancel whenever you like."
      sections={[
        { title: "Canceling", body: <p>The workspace owner can cancel under Billing, Manage billing. The plan stays active until the end of the month you paid for, and you aren&apos;t charged again.</p> },
        { title: "When we refund", body: <ul>
          <li>You were charged twice, or the wrong amount.</li>
          <li>You were charged after you had canceled.</li>
          <li>The service was unusable for a large part of the month because of a fault on our side.</li>
          <li>The law where you live gives you a right to a refund.</li>
        </ul> },
        { title: "Otherwise", body: <p>Months that have started aren&apos;t refunded, in full or in part, and neither are unused checks or add-ons.</p> },
        { title: "How to ask", body: <p>Write to <SupportEmail /> within 60 days of the charge, from the workspace owner&apos;s email address, with the invoice number. Never send your card number. Refunds go back to the card you paid with; banks usually take 5 to 10 days to show them.</p> },
        { title: "A charge you don't recognize", body: <p>Write to us before you dispute it with your bank. We can look it up and refund a wrong charge directly. A dispute pauses the workspace until the bank decides.</p> },
      ]} />
  );
}
