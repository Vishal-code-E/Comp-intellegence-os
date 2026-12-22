import type { Metadata } from "next";
import Link from "next/link";
import { LegalPage } from "@/components/marketing/legal-page";

export const metadata: Metadata = { title: "Privacy Policy", description: "What compeior stores about you and why." };

// Draft written from what the code stores. Have it reviewed by a lawyer, and
// name the legal entity and its address, before launch.
export default function PrivacyPage() {
  return (
    <LegalPage
      title="Privacy Policy"
      updated="December 22, 2026"
      intro={<p>This policy explains what compeior stores about the people who use it, why, who helps us process it, and the choices you have. compeior watches public business web pages; it is not designed to collect personal data about anyone else.</p>}
      sections={[
        { heading: "What we store", body: <ul>
          <li><strong>Account:</strong> your email address, optional name, a one-way hash of your password (never the password itself), and the Google or Microsoft account you sign in with, if any.</li>
          <li><strong>Workspaces:</strong> the workspaces you belong to, your role, and your notification settings.</li>
          <li><strong>Sessions and security:</strong> when you signed in, your IP address and browser name for each session, and an audit log of actions in your workspaces.</li>
          <li><strong>Billing:</strong> your plan and payment status. Card details go to Stripe and never reach us.</li>
          <li><strong>Messages:</strong> what you send through the contact form.</li>
          <li><strong>Usage and errors:</strong> counts of checks, and error reports that leave out personal data.</li>
        </ul> },
        { heading: "Why we use it", body: <ul>
          <li>To run your account and workspaces, sign you in and keep them secure (performing our contract with you).</li>
          <li>To send emails you need: verification, invitations, password resets, alerts and the weekly brief, which you can turn off in Settings.</li>
          <li>To bill paid plans and meet tax and accounting duties (legal obligation).</li>
          <li>To keep the service reliable and prevent abuse (legitimate interest).</li>
        </ul> },
        { heading: "Cookies", body: <p>We use one essential cookie that keeps you signed in, plus a short-lived one during Google or Microsoft sign-in. We do not use advertising or tracking cookies. Your theme choice is kept in your browser&apos;s local storage.</p> },
        { heading: "Who processes data for us", body: <>
          <p>We share data only with providers that help run the service, under contracts that limit their use of it:</p>
          <ul>
            <li>hosting, database and email delivery providers;</li>
            <li>Stripe, for payments;</li>
            <li>Google and Microsoft, only if you choose to sign in with them;</li>
            <li>Anthropic, only when your workspace uses the assistant: your question and the relevant workspace data are sent to answer it, and are not used to train models.</li>
          </ul>
          <p>Some providers may process data outside your country, under safeguards such as standard contractual clauses.</p>
        </> },
        { heading: "How long we keep it", body: <p>We keep account data while your account exists. Sessions are removed 30 days after they end, and read notifications after 90 days. Billing records are kept as long as tax law requires. When you delete your account, your email, name, password and sign-in links are erased at once; audit entries keep only an anonymous reference.</p> },
        { heading: "Your rights", body: <>
          <p>You can see, correct, export and delete your data:</p>
          <ul>
            <li>change your name in Settings;</li>
            <li>download your data in Settings, under Your account;</li>
            <li>delete your account in Settings, under Your account.</li>
          </ul>
          <p>Depending on where you live, you may also object to or restrict some processing, and complain to your data protection authority. For any request, <Link className="font-bold text-cobalt hover:underline" href="/contact">contact us</Link>.</p>
        </> },
        { heading: "Changes", body: <p>We will post changes here and tell account owners about significant ones by email.</p> },
      ]}
    />
  );
}
