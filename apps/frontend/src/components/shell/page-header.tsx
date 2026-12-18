import * as React from "react";

/** Page title row (the handoff's `.title`). */
export function PageHeader({ title, description, actions, eyebrow }: {
  title: React.ReactNode; description?: React.ReactNode; actions?: React.ReactNode; eyebrow?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-5">
      <div className="min-w-0">
        {eyebrow && <div className="mb-2.5">{eyebrow}</div>}
        <h1 className="text-[clamp(1.95rem,2.6vw,2.65rem)] font-bold leading-[1.16] tracking-[-0.055em] [overflow-wrap:anywhere] [text-wrap:balance]">{title}</h1>
        {description && <div className="mt-[7px] text-steel">{description}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-3">{actions}</div>}
    </div>
  );
}

/** Section heading inside a page. */
export function SectionTitle({ id, children, actions }: { id?: string; children: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <h2 id={id} className="text-[1.45rem] font-bold leading-[1.16] tracking-[-0.045em]">{children}</h2>
      {actions}
    </div>
  );
}
