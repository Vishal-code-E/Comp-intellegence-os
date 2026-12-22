import type { Metadata } from "next";
import Link from "next/link";
import { LegalPage } from "@/components/marketing/legal-page";

export const metadata: Metadata = { title: "Terms of Service", description: "The terms for using compeior." };

// Draft written from how the product works. Have it reviewed by a lawyer
// for your company and jurisdiction before launch.
export default function TermsPage() {
  return (
    <LegalPage
      title="Terms of Service"
      updated="December 22, 2026"
      intro={<p>These terms cover your use of compeior, a service that watches public competitor web pages (pricing, product and changelog pages) and reports what changed. By creating an account or using the service you agree to them. If you use compeior for an organization, you accept them on its behalf.</p>}
      sections={[
        { heading: "Your account", body: <>
          <p>Keep your sign-in details safe and tell us at once if you think someone else has used your account. You are responsible for what happens in your workspaces, including what your invited members do.</p>
          <p>You must be at least 16 and able to enter a contract.</p>
        </> },
        { heading: "What you may monitor", body: <>
          <p>compeior only collects publicly available pages. It follows each site&apos;s robots.txt, identifies itself, limits how often it visits a site, and stops when a site blocks automated access. You agree not to use compeior to:</p>
          <ul>
            <li>reach pages behind a login, paywall or access control;</li>
            <li>collect personal data about individuals;</li>
            <li>overload, attack or disrupt any site, or try to get around our limits or a site&apos;s blocking;</li>
            <li>break any law or the rights of others.</li>
          </ul>
          <p>We may pause a page, a source or an account that we believe breaks these rules.</p>
        </> },
        { heading: "Plans, trials and payment", body: <>
          <p>Paid plans are billed in advance each cycle through our payment provider, Stripe. Prices, included checks and seats are shown on the pricing page and in Billing. A trial ends at its stated date; if you have not subscribed by then, new checks pause and your data is kept.</p>
          <p>If a payment fails, checks keep running for a grace period, then pause until payment succeeds. You can cancel at any time in Billing; the plan runs until the end of the paid cycle. Except where the law requires otherwise, fees already paid are not refunded.</p>
        </> },
        { heading: "Your data", body: <>
          <p>You own the competitors, watchlists, notes and settings you add. We use them only to provide the service, as the <Link className="font-bold text-cobalt hover:underline" href="/privacy">Privacy Policy</Link> describes. Snapshots of public pages and the changes we detect are kept as evidence for your workspace.</p>
          <p>You can export your personal data and delete your account or a workspace at any time in Settings.</p>
        </> },
        { heading: "The service", body: <>
          <p>We work to keep compeior available and accurate, but websites change in ways we cannot always read. Detected prices and changes may be incomplete or wrong; check the evidence before you rely on them. The service is provided &quot;as is&quot;, without warranties beyond those the law requires.</p>
          <p>To the extent the law allows, our total liability for any claim is limited to the fees you paid us in the twelve months before it, and we are not liable for indirect or consequential losses.</p>
        </> },
        { heading: "Ending use", body: <p>You can stop using compeior and delete your account at any time. We may suspend or end an account that breaks these terms, after notice where we reasonably can.</p> },
        { heading: "Changes and contact", body: <p>We will tell account owners about material changes to these terms before they take effect. Questions: <Link className="font-bold text-cobalt hover:underline" href="/contact">contact us</Link>.</p> },
      ]}
    />
  );
}
