"use client";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import * as React from "react";
import { Icon } from "@/components/brand/icon";
import { cn } from "@/lib/utils";

export const Dialog = DialogPrimitive.Root;
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;

/**
 * Modal dialog (Radix): focus is trapped, Escape and the close button
 * dismiss it, and focus returns to the trigger. Styled after the
 * handoff's <dialog>: 16px corners, line border, blurred navy backdrop.
 */
export function DialogContent({ className, children, title, description }: {
  className?: string; children: React.ReactNode; title: string; description?: string;
}) {
  // Dialogs opened without a <DialogTrigger> (e.g. from a list row) still
  // return focus to whatever opened them.
  const [opener] = React.useState(() => (typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null)));
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-[#07193388] backdrop-blur-[4px]" />
      <DialogPrimitive.Content
        onCloseAutoFocus={(e) => {
          if (opener && opener !== document.body && opener.isConnected) {
            e.preventDefault();
            opener.focus();
          }
        }}
        className={cn(
          "fixed left-1/2 top-1/2 z-50 grid max-h-[90svh] w-[min(94%,500px)] -translate-x-1/2 -translate-y-1/2 gap-[18px] overflow-y-auto rounded-2xl border border-line bg-white p-[19px] text-ink shadow-soft [overflow-wrap:anywhere] tablet:p-6",
          className,
        )}
        {...(description ? {} : { "aria-describedby": undefined })}
      >
        <div className="flex items-start justify-between gap-4">
          <div className="grid gap-1">
            <DialogPrimitive.Title className="text-[1.45rem] font-bold leading-[1.16] tracking-[-0.045em]">{title}</DialogPrimitive.Title>
            {description && <DialogPrimitive.Description className="text-[0.93rem] text-steel">{description}</DialogPrimitive.Description>}
          </div>
          <DialogPrimitive.Close className="-mr-1 mt-1 rounded-md p-1 text-ink hover:bg-mist" aria-label="Close">
            <Icon name="close" />
          </DialogPrimitive.Close>
        </div>
        {children}
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}
