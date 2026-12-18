import { Tag } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { Brand } from "@/components/brand/icon";

/** Split layout from the handoff: alpine art on the left (hidden on small
 * screens), the form on the right. */
export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-dvh desk:grid-cols-[minmax(0,48%)_minmax(0,1fr)]">
      <aside aria-hidden className="relative hidden overflow-hidden bg-navy text-white desk:block">
        <Image src="/brand/alps.webp" alt="" fill priority sizes="48vw" className="object-cover object-[30%_100%] opacity-90" />
        <div className="absolute inset-0 bg-[linear-gradient(180deg,#071933_0%,#071933ee_22%,#0b264d88_52%,transparent_78%)]" />
        <div className="relative flex h-full flex-col p-14">
          <Brand className="gap-2 text-[1.4rem] text-white" markClassName="size-[32px] text-white" />
          <div className="mt-[18vh] max-w-[430px]">
            <span className="inline-flex items-center gap-2 rounded-[10px] border border-white/40 px-3.5 py-2 text-[0.92rem]"><Tag className="size-4" /> Pricing change</span>
            <p className="mt-6 text-[clamp(2.6rem,4.2vw,3.6rem)] font-bold leading-[1.04] tracking-[-0.06em]">Keep the market <em className="block">in sight.</em></p>
            <p className="mt-5 text-[1.05rem] leading-[1.6] text-white/90">Compare plans, follow price changes and see the source behind each update.</p>
          </div>
        </div>
      </aside>
      <div className="flex min-h-dvh flex-col bg-white px-[clamp(20px,5vw,42px)] py-7">
        <header className="flex items-center justify-between desk:justify-end">
          <Link href="/" aria-label="Signalmark home" className="desk:hidden"><Brand className="gap-[7px] text-[1.2rem]" markClassName="size-[27px] text-cobalt" /></Link>
          <Link href="/" className="text-[0.92rem] text-steel hover:text-cobalt">Back to site</Link>
        </header>
        <main id="main" className="grid flex-1 place-items-center py-10">
          <div className="w-full max-w-[416px]">{children}</div>
        </main>
        <footer className="flex flex-wrap items-center justify-between gap-3 text-[0.86rem] text-steel">
          <span>© {new Date().getFullYear()} Signalmark</span>
          <Link href="/contact" className="font-bold text-cobalt">Contact us</Link>
        </footer>
      </div>
    </div>
  );
}
