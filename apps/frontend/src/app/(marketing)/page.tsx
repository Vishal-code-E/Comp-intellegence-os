import { Icon } from "@/components/brand/icon";
import { HeroActions, PlanCards, SiteFooter, UseCases } from "@/components/marketing/sections";
import { SiteHeader } from "@/components/marketing/site-header";
import { ProductPreview } from "@/components/marketing/product-preview";

const FAQ = [
  {
    q: "Which pages can I track?",
    a: "Public pricing pages, product pages and release notes that allow automated access, including pages that load with JavaScript. Private portals, logged-in pages and social accounts are out of scope.",
  },
  {
    q: "How do I know a change is real?",
    a: "A change is reported only after it is seen on two consecutive checks. Each event links to the captured page, the previous and confirmed values, and when they were observed. A failed check never overwrites the last confirmed value.",
  },
  {
    q: "How does a team share checks?",
    a: "One check of a page uses one unit for the whole workspace, however many teammates read the result. On Growth, 50 pages checked twice daily use 3,000 checks in 30 days.",
  },
  {
    q: "Do you bypass robots.txt or blocking?",
    a: "No. If a site's robots.txt or blocking stops collection, the page is marked blocked and explained. There is no override.",
  },
  {
    q: "Can I share a weekly brief?",
    a: "Yes. The weekly brief summarizes confirmed changes by competitor with links to the evidence. Print it or save it as a PDF for your team.",
  },
];

const STEPS = [
  { n: "01", title: "Add a competitor", body: "Enter a website. Discovery reads its navigation and sitemap on our servers and suggests the pages worth watching, with the reason for each." },
  { n: "02", title: "Choose what to monitor", body: "Pick pricing, product and release-note pages, and how often to check them. You see how many checks that uses before anything is added." },
  { n: "03", title: "Review confirmed changes", body: "Price moves, new plans, releases and product changes appear in the feed and the weekly brief, each with its before-and-after evidence." },
];

const H2 = "text-[clamp(2.3rem,4vw,3.6rem)] font-normal leading-[1.16] tracking-[-0.06em] [&_em]:text-[#416daf]";

export default function HomePage() {
  return (
    <>
      <div className="absolute inset-x-0 top-0 z-[4] text-white">
        <SiteHeader />
      </div>
      <main id="main">
        <div className="sm-scene pt-[70px] tablet:pt-[86px]">
          <section className="relative z-[1] px-2 pt-10 text-center tiny:px-4 tiny:pt-[57px] tablet:pt-[clamp(48px,4.2vw,75px)]">
            <h1 className="sm-hero-title">Stay ahead of every<br /><em>competitor move.</em></h1>
            <p className="sm-hero-lede mx-auto mb-6 mt-[21px] px-1 tablet:mb-[27px] tablet:mt-[23px]">
              Track competitor pricing pages, plans and trials. <br />Get a weekly brief with the evidence behind every update.
            </p>
            <HeroActions />
          </section>
          <div className="sm-flag sm-flag-left" aria-hidden="true"><span><Icon name="tag" />Pricing change</span><b /></div>
          <div className="sm-flag sm-flag-right" aria-hidden="true"><span><Icon name="cube" />Plan added</span><b /></div>
        </div>

        <div className="sm-frame">
          <ProductPreview />
        </div>

        <div className="mx-auto w-[min(1100px,89%)]">
          <section id="how" className="scroll-mt-4 border-b border-line py-[60px] tablet:py-[95px]">
            <div className="mb-4 text-[0.78rem] font-bold tracking-[0.11em] text-cobalt">HOW IT WORKS</div>
            <h2 className={`${H2} mb-5`}>From a website to <em>verified changes.</em></h2>
            <ol className="mt-8 grid gap-4 tablet:grid-cols-3">
              {STEPS.map((st) => (
                <li key={st.n} className="rounded-2xl border border-line p-6">
                  <span className="text-[0.85rem] font-bold text-cobalt">{st.n}</span>
                  <h3 className="mt-3 text-[1.3rem] font-bold tracking-[-0.04em]">{st.title}</h3>
                  <p className="mt-2 text-steel">{st.body}</p>
                </li>
              ))}
            </ol>
          </section>

          <section id="use" className="scroll-mt-4 border-b border-line py-[60px] tablet:py-[95px]">
            <div className="mb-4 text-[0.78rem] font-bold tracking-[0.11em] text-cobalt">USE CASES</div>
            <h2 className={`${H2} mb-5`}>A closer look at <em>what changed.</em></h2>
            <UseCases />
          </section>

          <section id="pricing" className="scroll-mt-4 border-b border-line py-[60px] tablet:py-[95px]">
            <div className="mb-4 text-[0.78rem] font-bold tracking-[0.11em] text-cobalt">PRICING</div>
            <h2 className={`${H2} mb-5`}>One watchlist for <em>your team.</em></h2>
            <p className="text-steel">Monthly plans in USD. New workspaces start with a 30-day Starter trial, and each workspace shares one monitoring allowance.</p>
            <PlanCards />
            <p className="text-[0.9rem] text-steel">
              A check covers one page at one point in time. Actual frequency depends on your plan’s check allowance. Payments are handled by Stripe.
            </p>
          </section>

          <section id="faq" className="scroll-mt-4 py-[60px] tablet:grid tablet:grid-cols-[40%_auto] tablet:gap-[6%] tablet:py-[95px]">
            <h2 className={`${H2} mb-[34px] tablet:mb-5`}>Common <em>questions.</em></h2>
            <div>
              {FAQ.map((f, i) => (
                <details key={f.q} className={`group border-b border-line ${i === 0 ? "pb-[21px] pt-[5px]" : "py-[21px]"}`}>
                  <summary className="flex cursor-pointer list-none justify-between gap-5 rounded-sm text-[1.09rem] font-bold [&::-webkit-details-marker]:hidden">
                    {f.q}
                    <span aria-hidden="true" className="group-open:hidden">+</span>
                    <span aria-hidden="true" className="hidden group-open:inline">−</span>
                  </summary>
                  <p className="mt-[13px] text-steel">{f.a}</p>
                </details>
              ))}
            </div>
          </section>
        </div>
      </main>
      <SiteFooter />
    </>
  );
}
