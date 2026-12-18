import { Activity, Bookmark, ChevronRight, Eye, FileText, Gauge, ScanSearch, Users } from "lucide-react";
import { Brand } from "@/components/brand/icon";

/**
 * A static picture of the app for the marketing page. It is markup, not the
 * app: no requests, no state, and it says it shows illustrative data.
 */

const ROWS = [
  { company: "Northstar", tile: "bg-[#e9efff] text-cobalt", tag: "Price increase", tagCls: "bg-[#ffebef] text-[#a23047]", title: "Pro plan increased by 20%", from: "$25", to: "$30", when: "2h ago" },
  { company: "Layer", tile: "bg-[#f4eaff] text-[#7a3fc2]", tag: "Price decrease", tagCls: "bg-[#def6ee] text-[#08674e]", title: "Starter plan decreased by 25%", from: "$20", to: "$15", when: "Yesterday" },
  { company: "Fieldnote", tile: "bg-[#fff2da] text-[#8b4f02]", tag: "Plan added", tagCls: "bg-[#e9efff] text-[#2751bb]", title: "Team plan added", from: "", to: "$12", when: "3 days ago" },
  { company: "Northstar", tile: "bg-[#e9efff] text-cobalt", tag: "Trial change", tagCls: "bg-[#fff2da] text-[#8b4f02]", title: "Free trial shortened to 7 days", from: "", to: "", when: "5 days ago" },
];

const NAV = [
  { icon: Gauge, label: "Overview" },
  { icon: Eye, label: "Watchlist" },
  { icon: ScanSearch, label: "Find pages" },
  { icon: Activity, label: "Change feed", active: true },
  { icon: FileText, label: "Weekly brief" },
  { icon: Bookmark, label: "Saved" },
  { icon: Users, label: "Team & invites" },
];

export function ProductPreview() {
  return (
    <figure className="m-0">
      <div aria-hidden className="pointer-events-none select-none overflow-hidden rounded-[18px] bg-mist text-left text-ink desk:grid desk:grid-cols-[205px_minmax(0,1fr)]">
        <div className="hidden border-r border-line bg-white p-4 desk:block">
          <Brand className="gap-[7px] text-[1.05rem]" markClassName="size-[24px] text-cobalt" />
          <div className="mt-5 rounded-xl border border-line p-2.5">
            <p className="text-[0.82rem] font-bold">Pricing team</p>
            <p className="text-[0.74rem] text-steel">Growth plan</p>
          </div>
          <p className="mt-5 text-[0.66rem] tracking-[0.1em] text-steel">MONITORING</p>
          <ul className="mt-2 grid gap-0.5 text-[0.84rem]">
            {NAV.map(({ icon: I, label, active }) => (
              <li key={label} className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 ${active ? "bg-[#e9efff] font-bold text-cobalt" : "text-[#374765]"}`}>
                <I className="size-4" /> {label}
              </li>
            ))}
          </ul>
        </div>
        <div className="grid gap-3.5 p-4 tablet:p-6">
          <div className="flex items-end justify-between gap-4">
            <div>
              <p className="text-[1.5rem] font-bold tracking-[-0.05em] tablet:text-[1.9rem]">Change feed</p>
              <p className="text-[0.84rem] text-steel">Confirmed competitor changes, newest first</p>
            </div>
            <span className="hidden rounded-lg border border-line bg-white px-3 py-2 text-[0.82rem] phone:block">All companies</span>
          </div>
          <ul className="overflow-hidden rounded-2xl border border-line bg-white">
            {ROWS.map((r) => (
              <li key={r.title} className="flex items-center gap-3 border-t border-[#edf0f5] px-3.5 py-3 first:border-0 tablet:px-5 tablet:py-3.5">
                <span className={`grid size-[30px] shrink-0 place-items-center rounded-lg text-[0.86rem] font-bold ${r.tile}`}>{r.company[0]}</span>
                <span className="grid min-w-0 flex-1 gap-0.5">
                  <span className="flex flex-wrap items-center gap-2 text-[0.88rem] font-bold">{r.company}
                    <span className={`hidden rounded-md px-1.5 py-0.5 text-[0.7rem] phone:inline ${r.tagCls}`}>{r.tag}</span></span>
                  <span className="truncate text-[0.84rem] text-[#374765]">{r.title}</span>
                </span>
                {r.to && <span className="hidden whitespace-nowrap text-[0.88rem] font-bold tablet:inline">{r.from && <>{r.from} → </>}{r.to}</span>}
                <span className="hidden whitespace-nowrap text-[0.76rem] text-steel phone:inline">{r.when}</span>
                <ChevronRight className="size-4 text-steel" />
              </li>
            ))}
          </ul>
        </div>
      </div>
      <figcaption className="sr-only">Illustration of the Signalmark change feed with example companies and prices.</figcaption>
    </figure>
  );
}

/** Before/after evidence card for the use-case section (illustrative). */
export function EvidenceIllustration({ variant }: { variant: number }) {
  const cases = [
    { company: "Northstar", page: "northstar.example/pricing", label: "Pro plan, per user / month", before: "$25", after: "$30", tag: "Price increase +20%" },
    { company: "Layer", page: "layer.example/pricing", label: "SSO", before: "Business plan", after: "Pro plan", tag: "Packaging change" },
    { company: "Fieldnote", page: "fieldnote.example/pricing", label: "Free trial", before: "14 days", after: "7 days", tag: "Trial change" },
  ];
  const c = cases[variant % cases.length];
  return (
    <figure className="m-0 grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-bold">{c.company} <span className="font-normal text-steel">· {c.page}</span></p>
        <span className="rounded-md bg-[#e9efff] px-2 py-1 text-[0.78rem] font-bold text-[#2751bb]">{c.tag}</span>
      </div>
      <div className="grid gap-3 phone:grid-cols-2">
        {[["Previous observation", c.before, "bg-mist"], ["Confirmed observation", c.after, "bg-[#eef4ff]"]].map(([h, v, bg]) => (
          <div key={h} className={`rounded-xl border border-line p-4 ${bg}`}>
            <p className="text-[0.8rem] text-steel">{h}</p>
            <p className="mt-1 text-[1.7rem] font-bold tracking-[-0.05em]">{v}</p>
            <p className="text-[0.82rem] text-steel">{c.label}</p>
          </div>
        ))}
      </div>
      <figcaption className="text-[0.82rem] text-steel">Illustrative example. Each real change links to the captured page and the two checks that confirmed it.</figcaption>
    </figure>
  );
}
