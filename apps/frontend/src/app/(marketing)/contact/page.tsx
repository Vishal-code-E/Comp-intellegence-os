import type { Metadata } from "next";
import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import { ContactForm } from "@/components/marketing/contact-form";
import { SiteFooter } from "@/components/marketing/sections";
import { SiteHeader } from "@/components/marketing/site-header";

export const metadata: Metadata = {
  title: "Contact",
  description: "Questions about Signalmark plans, monitoring or your workspace.",
};

export default function ContactPage() {
  return (
    <>
      <div className="relative overflow-hidden bg-navy text-white">
        <div aria-hidden className="absolute inset-0 bg-[url(/brand/alps.webp)] bg-cover bg-[center_70%] opacity-55" />
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(180deg,#071933_0%,#071933cc_30%,#0b264d66_70%,#071933_100%)]" />
        <div className="relative"><SiteHeader /></div>
        <main id="main" className="relative mx-auto grid w-[min(var(--page),89%)] items-center gap-10 pb-20 pt-10 desk:grid-cols-[minmax(0,1fr)_minmax(0,534px)] desk:pb-24 desk:pt-16">
          <div>
            <h1 className="text-[clamp(2.8rem,4.6vw,4rem)] font-normal leading-[1.08] tracking-[-0.06em]">Let&apos;s talk about <em className="block text-glacier">your market.</em></h1>
            <p className="mt-5 max-w-[400px] text-[1.05rem] leading-[1.6] text-white/90">
              Planning a rollout or troubleshooting a page? Tell us which pages you want to follow and how your team works.
            </p>
            <Link href="/#pricing" className="mt-6 inline-flex items-center gap-1.5 font-bold">Compare plans <ArrowUpRight aria-hidden className="size-4" /></Link>
          </div>
          <div className="rounded-2xl bg-white p-[clamp(22px,3vw,38px)] text-ink shadow-soft"><ContactForm /></div>
        </main>
      </div>
      <SiteFooter />
    </>
  );
}
