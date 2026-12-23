import type { Metadata } from "next";
import Link from "next/link";
import { LegalPage, SupportEmail } from "@/components/marketing/legal-page";
import { LEGAL, LEGAL_READY } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Terms of Service", description: "The agreement for using compeior.", robots: { index: LEGAL_READY },
};

export default function TermsPage() {
  return (
    <LegalPage title="Terms of Service"
      intro={`These terms are the agreement between you and ${LEGAL.entity} ("we") for using compeior. By creating an account or subscribing, you accept them. If you use compeior for a company, you confirm that you may accept them for it.`}
      sections={[
        { title: "The service", body: <p>compeior checks public web pages that you choose, records what they say, and reports changes. It reads public pages only, respects robots.txt and doesn&apos;t get around blocking. A page can change, block us or be unavailable, so we can&apos;t promise that every change is found, or found at once.</p> },
        { title: "Your account", body: <p>You must be at least 16 and able to enter a contract. Give accurate details, keep your password to yourself, and tell us if you think somebody else has access. You are responsible for what members of your workspace do. One person may run one free trial workspace at a time.</p> },
        { title: "Acceptable use", body: <ul>
          <li>Don&apos;t use compeior to break the law or somebody else&apos;s rights, or to monitor private individuals.</li>
          <li>Don&apos;t try to get around limits, test our security without permission, or disrupt the service.</li>
          <li>Don&apos;t pay with a card you aren&apos;t allowed to use.</li>
        </ul> },
        { title: "Subscriptions and payment", body: <>
          <p>Plans are paid monthly in advance, in US dollars, through Stripe. The first payment is taken when you subscribe, also during a free trial, which then ends. The subscription renews every month until you cancel. Taxes are added where the law requires it.</p>
          <p>Upgrades and add-ons start at once, and you pay the difference for the rest of the month. Downgrades start with the next month.</p>
          <p>If a renewal payment fails, checks continue for 7 days and then pause until it is paid. If a payment is disputed with the bank, checks and purchases pause until that is resolved. Please contact us first; we can usually fix it faster.</p>
          <p>We may change prices for later months and will tell you by email at least 30 days before.</p>
        </> },
        { title: "Canceling", body: <p>Cancel anytime in your workspace under Billing, Manage billing. You keep the plan until the end of the month you paid for. Refunds are covered by the <Link href="/refunds" className="font-bold text-cobalt underline">Refund Policy</Link>. You can delete your account or a workspace at any time under Settings, once its subscription is canceled.</p> },
        { title: "Your content and ours", body: <p>What you put into compeior stays yours; you let us process it to run the service. The software, design and name of compeior are ours. Pages that we record belong to their owners, and you are responsible for how you use what you find.</p> },
        { title: "Suspension", body: <p>We may suspend or close an account that breaks these terms, is used for fraud, or puts others at risk. Where we can, we tell you first.</p> },
        { title: "Liability", body: <p>compeior is provided as it is. Check important facts at the source before you act on them. As far as the law allows, we aren&apos;t liable for indirect losses or lost profit, and our total liability is limited to what you paid us in the 12 months before the claim. Nothing here limits liability that the law doesn&apos;t let us limit, or your rights as a consumer.</p> },
        { title: "Changes and law", body: <p>We tell you by email or in the app before an important change to these terms takes effect. The law of {LEGAL.jurisdiction} applies, along with any consumer protection rules of the country you live in.</p> },
        { title: "Contact", body: <p>Write to <SupportEmail />.</p> },
      ]} />
  );
}
