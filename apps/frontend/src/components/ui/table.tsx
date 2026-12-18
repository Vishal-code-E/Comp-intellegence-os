import * as React from "react";
import { cn } from "@/lib/utils";

/** The handoff's `.table`: wide tables scroll inside their own region. */
export function Table({ className, caption, wrapperClassName, ...props }: React.TableHTMLAttributes<HTMLTableElement> & {
  caption?: string; wrapperClassName?: string;
}) {
  return (
    <div role="region" aria-label={caption} tabIndex={caption ? 0 : undefined}
      className={cn("max-w-full overflow-x-auto rounded-[10px] border border-line bg-white tablet:rounded-[14px]", wrapperClassName)}>
      <table className={cn("w-full border-collapse text-left text-[0.93rem]", className)} {...props}>
        {caption && <caption className="sr-only">{caption}</caption>}
        {props.children}
      </table>
    </div>
  );
}
export function THead(props: React.HTMLAttributes<HTMLTableSectionElement>) {
  return <thead className="bg-[#f0f4fa] text-[0.85rem] text-[#52637d]" {...props} />;
}
export function TBody({ className, ...props }: React.HTMLAttributes<HTMLTableSectionElement>) {
  return <tbody className={cn("[&>tr:hover>td]:bg-[#fbfcff] [&>tr:last-child>td]:border-0", className)} {...props} />;
}
export function Th({ className, ...props }: React.ThHTMLAttributes<HTMLTableCellElement>) {
  return <th scope="col" className={cn("whitespace-nowrap border-b border-line p-3 font-normal tablet:px-[18px] tablet:py-3.5", className)} {...props} />;
}
export function Td({ className, ...props }: React.TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn("border-b border-line p-3 align-top tablet:px-[18px] tablet:py-3.5", className)} {...props} />;
}
