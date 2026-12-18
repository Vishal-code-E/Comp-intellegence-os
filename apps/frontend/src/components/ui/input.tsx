import { ChevronDown } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

const CONTROL =
  "w-full min-w-0 rounded-control border border-[#ced7e4] bg-white px-3.5 text-base text-ink shadow-[0_1px_2px_#08192e07] placeholder:text-[#8692a6] disabled:cursor-not-allowed disabled:bg-mist disabled:opacity-70 aria-[invalid=true]:border-alert";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input ref={ref} className={cn(CONTROL, "min-h-11 py-2", className)} {...props} />
  ),
);
Input.displayName = "Input";

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => (
    <textarea ref={ref} className={cn(CONTROL, "min-h-[110px] resize-y py-3", className)} {...props} />
  ),
);
Textarea.displayName = "Textarea";

/** Native select with the handoff's chevron. */
export const Select = React.forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(
  ({ className, children, ...props }, ref) => (
    <span className={cn("relative block min-w-0", className)}>
      <select ref={ref} className={cn(CONTROL, "min-h-11 cursor-pointer appearance-none py-2 pr-10")} {...props}>
        {children}
      </select>
      <ChevronDown aria-hidden className="pointer-events-none absolute right-3.5 top-1/2 size-4 -translate-y-1/2 text-steel" />
    </span>
  ),
);
Select.displayName = "Select";

export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn("text-[0.91rem] font-bold leading-tight", className)} {...props} />;
}

export function Field({ label, htmlFor, hint, error, children, className }: {
  label: React.ReactNode; htmlFor: string; hint?: React.ReactNode; error?: string | null; children: React.ReactNode; className?: string;
}) {
  return (
    <div className={cn("grid min-w-0 content-start gap-[7px]", className)}>
      <Label htmlFor={htmlFor}>{label}</Label>
      {children}
      {hint && <p id={`${htmlFor}-hint`} className="text-[0.84rem] text-steel">{hint}</p>}
      {error && <p role="alert" className="text-[0.84rem] text-alert">{error}</p>}
    </div>
  );
}
