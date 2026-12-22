import Link from "next/link";
import type * as React from "react";
import { LEGAL, LEGAL_READY } from "@/lib/legal";
import { SiteFooter } from "./sections";
import { SiteHeader } from "./site-header";

export type LegalSection = { title: string; body: React.ReactNode };

export function SupportEmail() {
  return LEGAL_READY
    ? <a href={`mailto:${LEGAL.supportEmail}`} className="font-bold text-cobalt underline">{LEGAL.supportEmail}</a>
    : <>{LEGAL.supportEmail}</>;
}

/** Terms, Privacy and Refunds share this layout. */
export function LegalPage({ title, intro, sections }: { title: string; intro: string; sections: LegalSection[] }) {
  return (
    <>
      <div className="bg-navy text-white"><SiteHeader /></div>
      <main id="main" className="mx-auto w-[min(760px,89%)] py-14 desk:py-20">
        {!LEGAL_READY && (
          <p data-legal-draft className="mb-8 rounded-2xl border border-line bg-card p-4">
            <strong>Draft, not in force.</strong> The company details are missing, and a lawyer hasn&apos;t reviewed this page yet.
          </p>
        )}
        <h1 className="text-[clamp(2.2rem,4vw,3rem)] font-normal leading-[1.1] tracking-[-0.055em]">{title}</h1>
        <p className="mt-3 text-steel">In force from {LEGAL.effective}</p>
        <p className="mt-6 text-[1.05rem] leading-[1.65]">{intro}</p>
        {sections.map((s) => (
          <section key={s.title} className="mt-9">
            <h2 className="text-[1.3rem] font-bold tracking-[-0.04em]">{s.title}</h2>
            <div className="mt-3 grid gap-3 leading-[1.65] [&_ul]:grid [&_ul]:list-disc [&_ul]:gap-1.5 [&_ul]:pl-5">{s.body}</div>
          </section>
        ))}
        <p className="mt-10 border-t border-line pt-6 text-steel">
          {LEGAL.entity}, {LEGAL.address}. See also: <Link href="/terms" className="font-bold text-cobalt underline">Terms</Link>,{" "}
          <Link href="/privacy" className="font-bold text-cobalt underline">Privacy</Link>,{" "}
          <Link href="/refunds" className="font-bold text-cobalt underline">Refunds</Link>
        </p>
      </main>
      <SiteFooter />
    </>
  );
}
