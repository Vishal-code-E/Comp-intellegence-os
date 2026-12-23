import type { Metadata } from "next";
import { LegalPage, SupportEmail } from "@/components/marketing/legal-page";
import { LEGAL, LEGAL_READY } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Privacy Policy", description: "What compeior stores about you, why, and for how long.", robots: { index: LEGAL_READY },
};

export default function PrivacyPage() {
  return (
    <LegalPage title="Privacy Policy"
      intro={`${LEGAL.entity} is responsible for the personal data described here. We don't sell it, and we don't use it for advertising.`}
      sections={[
        { title: "What we store", body: <ul>
          <li><strong>Account:</strong> your email address, your name if you give it, and a protected form of your password. If you sign in with Google or Microsoft, the account identifier they send us.</li>
          <li><strong>Security:</strong> sign-in sessions with IP address and browser, and a log of important actions in a workspace.</li>
          <li><strong>Workspace:</strong> the pages you follow, what we find on them, your settings, your notifications and your messages to support.</li>
          <li><strong>Payments:</strong> your plan, invoices, and Stripe&apos;s reference numbers. Card numbers go to Stripe only; we never receive them.</li>
        </ul> },
        { title: "Why", body: <p>To provide the service you signed up for, to take payment and keep the accounts the law asks for, to protect accounts against misuse and fraud, and to answer you.</p> },
        { title: "Who else handles it", body: <ul>
          <li>Stripe, for payments, tax and fraud checks</li>
          <li>Our hosting providers, for the website, servers and database</li>
          <li>Our email provider, for the messages we send you</li>
          <li>Google or Microsoft, if you use them to sign in</li>
          <li>Anthropic, for the assistant&apos;s answers where it is turned on</li>
          <li>Our error monitoring provider, for technical reports when something fails</li>
        </ul> },
        { title: "Other countries", body: <p>Some of these companies process data in the United States or other countries. Where the law asks for it, we rely on approved safeguards such as standard contractual clauses.</p> },
        { title: "Cookies", body: <p>We use only the cookies needed to sign you in and keep your session safe. Your theme choice stays in your browser.</p> },
        { title: "How long", body: <p>Account and workspace data stay while your account exists. Sessions are deleted about 30 days after they end, sent emails and messages to support after about 30 days, and read notifications after 90. Payment messages from Stripe, which contain billing names and email addresses, are cleared after 90 days. Invoices are kept as long as tax law requires. When you delete your account, your email address, name, password and sign-in links are erased and your sessions end at once; the activity log keeps only an anonymous reference.</p> },
        { title: "Your rights", body: <p>You can download your data, correct your name and delete your account yourself under Settings, in &quot;Your account&quot; and &quot;Your profile&quot;. For anything else, write to <SupportEmail />. You can also complain to your data protection authority.</p> },
      ]} />
  );
}
