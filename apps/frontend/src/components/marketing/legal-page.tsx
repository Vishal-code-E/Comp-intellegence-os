import { SiteFooter } from "./sections";
import { SiteHeader } from "./site-header";

export type LegalSection = { heading: string; body: React.ReactNode };

/** Terms and Privacy: a plain, readable document page in the site chrome. */
export function LegalPage({ title, updated, intro, sections }: {
  title: string; updated: string; intro: React.ReactNode; sections: LegalSection[];
}) {
  return (
    <>
      <div className="bg-navy text-white"><SiteHeader /></div>
      <main id="main" className="mx-auto w-[min(760px,89%)] pb-20 pt-12">
        <h1 className="text-[clamp(2.2rem,4vw,3rem)] font-normal leading-[1.1] tracking-[-0.04em]">{title}</h1>
        <p className="mt-3 text-steel">Last updated {updated}</p>
        <div className="mt-8 text-[1.02rem] leading-[1.7]">{intro}</div>
        {sections.map((s, i) => (
          <section key={s.heading} aria-labelledby={`s${i}`} className="mt-10">
            <h2 id={`s${i}`} className="text-[1.35rem] font-bold">{s.heading}</h2>
            <div className="mt-3 grid gap-3 text-[1.02rem] leading-[1.7] [&_ul]:grid [&_ul]:list-disc [&_ul]:gap-1.5 [&_ul]:pl-6">{s.body}</div>
          </section>
        ))}
      </main>
      <SiteFooter />
    </>
  );
}
