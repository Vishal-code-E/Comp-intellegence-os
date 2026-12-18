import * as React from "react";
import { cn } from "@/lib/utils";

/** The handoff's `.panel`: white, 1px line border, 16px radius. */
export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("min-w-0 rounded-2xl border border-line bg-white text-ink [overflow-wrap:anywhere]", className)} {...props} />;
}
export function CardHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex flex-col gap-1.5 p-5 pb-3 tablet:p-6 tablet:pb-3", className)} {...props} />;
}
export function CardTitle({ className, as: Tag = "h2", ...props }: React.HTMLAttributes<HTMLHeadingElement> & { as?: "h1" | "h2" | "h3" }) {
  return <Tag className={cn("text-[1.12rem] font-bold leading-[1.16] tracking-[-0.045em]", className)} {...props} />;
}
export function CardDescription({ className, ...props }: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("text-[0.93rem] text-steel", className)} {...props} />;
}
export function CardContent({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("p-5 pt-0 tablet:p-6 tablet:pt-0", className)} {...props} />;
}

/** A labelled figure (the handoff's `.stats section`). */
export function Stat({ label, value, note, className, children }: {
  label: React.ReactNode; value: React.ReactNode; note?: React.ReactNode; className?: string; children?: React.ReactNode;
}) {
  return (
    <section className={cn("relative min-w-0 overflow-hidden rounded-2xl border border-line bg-white px-3 py-3 tablet:px-[22px] tablet:py-5", className)}>
      <p className="min-h-[34px] text-[0.81rem] leading-[1.28] text-steel tablet:min-h-0 tablet:text-[0.92rem] tablet:leading-normal">{label}</p>
      <strong className="mt-1 block text-[1.32rem] font-bold leading-[1.2] tracking-[-0.055em] tablet:text-[1.86rem] desk:text-[2.16rem]">{value}</strong>
      {note && <p className="mt-0.5 hidden text-[0.8rem] text-steel tablet:block">{note}</p>}
      {children}
    </section>
  );
}
