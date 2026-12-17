import { AlertTriangle, CircleAlert, Info, OctagonAlert } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

const TONES = {
  info: { icon: Info, cls: "border-sky-300 bg-sky-50 text-sky-950 dark:border-sky-800 dark:bg-sky-950 dark:text-sky-50" },
  warning: { icon: AlertTriangle, cls: "border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-50" },
  danger: { icon: OctagonAlert, cls: "border-red-300 bg-red-50 text-red-950 dark:border-red-800 dark:bg-red-950 dark:text-red-50" },
  neutral: { icon: CircleAlert, cls: "border-border bg-muted text-foreground" },
} as const;

export function Alert({ tone = "info", title, children, className, role }: {
  tone?: keyof typeof TONES; title: React.ReactNode; children?: React.ReactNode; className?: string;
  role?: "alert" | "status";
}) {
  const { icon: Icon, cls } = TONES[tone];
  return (
    <div role={role ?? (tone === "danger" ? "alert" : "status")} className={cn("flex gap-3 rounded-lg border p-4 text-sm", cls, className)}>
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="grid gap-1">
        <p className="font-medium">{title}</p>
        {children && <div className="opacity-90">{children}</div>}
      </div>
    </div>
  );
}
