import { AlertTriangle, CircleAlert, Info, OctagonAlert } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

/** The handoff's `.notice`. */
const TONES = {
  info: { icon: Info, cls: "border-[#d2e5ff] bg-[#edf4ff] text-[#245291]" },
  warning: { icon: AlertTriangle, cls: "border-[#fae9c6] bg-[#fff6e6] text-[#885003]" },
  danger: { icon: OctagonAlert, cls: "border-[#f6cfd8] bg-[#fff0f3] text-[#93263c]" },
  neutral: { icon: CircleAlert, cls: "border-line bg-mist text-[#3f4f69]" },
} as const;

export function Alert({ tone = "info", title, children, className, role }: {
  tone?: keyof typeof TONES; title: React.ReactNode; children?: React.ReactNode; className?: string;
  role?: "alert" | "status";
}) {
  const { icon: Icon, cls } = TONES[tone];
  return (
    <div role={role ?? (tone === "danger" ? "alert" : "status")}
      className={cn("flex items-start gap-3 rounded-[11px] border p-3 text-[0.93rem] [overflow-wrap:anywhere] tablet:px-[17px] tablet:py-[15px]", cls, className)}>
      <Icon aria-hidden className="mt-0.5 size-[18px] shrink-0" />
      <div className="grid min-w-0 gap-1">
        <p className="font-bold">{title}</p>
        {children && <div>{children}</div>}
      </div>
    </div>
  );
}
