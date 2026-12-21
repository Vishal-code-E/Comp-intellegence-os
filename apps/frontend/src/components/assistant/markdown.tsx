import Link from "next/link";
import * as React from "react";

/**
 * The small Markdown subset the assistant is asked to write: paragraphs,
 * "-" / "1." lists, **bold**, `code` and links. Everything is rendered as
 * React text (never HTML), and links are kept only when they point inside
 * the app ("/…") or to an https:// page; anything else stays plain text.
 */
export function Markdown({ text }: { text: string }) {
  const blocks = text.replace(/\r\n/g, "\n").split(/\n{2,}/).map((b) => b.trim()).filter(Boolean);
  return (
    <div className="grid gap-3 leading-[1.62] [overflow-wrap:anywhere]">
      {blocks.map((block, i) => <Block key={i} block={block} />)}
    </div>
  );
}

const BULLET = /^\s*[-*•]\s+/;
const NUMBER = /^\s*\d+[.)]\s+/;

function Block({ block }: { block: string }) {
  const lines = block.split("\n");
  if (lines.every((l) => BULLET.test(l) || /^\s{2,}\S/.test(l))) {
    return <ul className="grid gap-1 pl-5 [list-style:disc]">{items(lines, BULLET)}</ul>;
  }
  if (lines.every((l) => NUMBER.test(l) || /^\s{2,}\S/.test(l))) {
    return <ol className="grid gap-1 pl-5 [list-style:decimal]">{items(lines, NUMBER)}</ol>;
  }
  return (
    <p>
      {lines.map((l, i) => (
        <React.Fragment key={i}>{i > 0 && <br />}<Inline text={l.replace(/^#+\s*/, "")} /></React.Fragment>
      ))}
    </p>
  );
}

/** List items; indented continuation lines join the item above. */
function items(lines: string[], marker: RegExp) {
  const out: string[] = [];
  for (const l of lines) {
    if (marker.test(l)) out.push(l.replace(marker, ""));
    else if (out.length) out[out.length - 1] += ` ${l.trim()}`;
  }
  return out.map((t, i) => <li key={i}><Inline text={t} /></li>);
}

const TOKEN = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)\s]+\))/g;

export function Inline({ text }: { text: string }) {
  const parts = text.split(TOKEN);
  return (
    <>
      {parts.map((part, i) => {
        if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
          return <strong key={i} className="font-bold text-foreground">{part.slice(2, -2)}</strong>;
        }
        if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
          return <code key={i} className="rounded-md bg-muted px-1.5 py-0.5 text-[0.9em]">{part.slice(1, -1)}</code>;
        }
        const link = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(part);
        if (link) return <SafeLink key={i} label={link[1]} href={link[2]} />;
        return <React.Fragment key={i}>{part}</React.Fragment>;
      })}
    </>
  );
}

function SafeLink({ label, href }: { label: string; href: string }) {
  const cls = "font-bold text-cobalt underline-offset-2 hover:underline";
  if (href.startsWith("/") && !href.startsWith("//")) return <Link href={href} className={cls}>{label}</Link>;
  if (/^https:\/\//i.test(href)) {
    return (
      <a href={href} target="_blank" rel="noreferrer noopener" className={cls}>
        {label}<span className="sr-only"> (opens in a new tab)</span>
      </a>
    );
  }
  return <>{label}</>;
}
