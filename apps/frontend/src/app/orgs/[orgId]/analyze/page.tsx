"use client";
import { Activity, ArrowUp, Gauge, Loader2, Plus, Sparkles, TriangleAlert } from "lucide-react";
import * as React from "react";
import { Result } from "@/components/assistant/analysis-result";
import { Markdown } from "@/components/assistant/markdown";
import { RecentChecks } from "@/components/assistant/recent-checks";
import { ErrorBlock } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { Button } from "@/components/ui/button";
import { SAMPLE_INPUT } from "@/lib/analyze";
import { type Entry, routeInput, toTurns } from "@/lib/assistant";
import { useAnalyze, useAsk, useAssistantStatus, useMe } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Pending = null | "analyze" | "assistant";

let seq = 0;
const nextId = () => `e${++seq}`;

/**
 * The workspace's first screen: one box, like a chat. Questions about the
 * workspace go to the optional assistant (Claude, through read-only tools on
 * the API); pricing links and pasted pricing go straight to the analyzer.
 * Without the assistant the box is the analyzer, as before. The conversation
 * lives in this page only: nothing is stored.
 */
export default function AnalyzePage() {
  const { orgId, role, readOnly } = useOrgCtx();
  const me = useMe();
  const status = useAssistantStatus(orgId);
  const assistantOn = status.data?.enabled === true;
  const analyze = useAnalyze(orgId);
  const ask = useAsk(orgId);
  const [entries, setEntries] = React.useState<Entry[]>([]);
  const [pending, setPending] = React.useState<Pending>(null);
  const [input, setInput] = React.useState("");
  const box = React.useRef<HTMLTextAreaElement>(null);
  const end = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    if (entries.length) end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [entries.length, pending]);

  const push = (e: Entry) => setEntries((list) => [...list, e]);

  function runAnalysis(text: string, typedName: string | null = null) {
    setPending("analyze");
    analyze.mutate(text, {
      onSuccess: (analysis) => push({ id: nextId(), kind: "analysis", analysis, typedName, input: text }),
      onError: (error) => push({ id: nextId(), kind: "error", error, retry: () => runAnalysis(text, typedName) }),
      onSettled: () => setPending(null),
    });
  }

  function runAssistant(history: Entry[]) {
    setPending("assistant");
    ask.mutate(toTurns(history), {
      onSuccess: (r) => push({ id: nextId(), kind: "reply", text: r.reply, analyses: r.analyses ?? [] }),
      onError: (error) => push({ id: nextId(), kind: "error", error, retry: () => runAssistant(history) }),
      onSettled: () => setPending(null),
    });
  }

  function send(raw: string) {
    const text = raw.trim();
    if (!text || pending) return;
    const user: Entry = { id: nextId(), kind: "user", text };
    const history = [...entries.filter((e) => e.kind !== "error"), user];
    setEntries((list) => [...list, user]);
    setInput("");
    if (routeInput(text, assistantOn) === "assistant") runAssistant(history);
    else runAnalysis(text);
  }

  function pasteInstead() {
    box.current?.focus();
  }

  const firstName = me.data?.display_name?.trim().split(/\s+/)[0];
  const started = entries.length > 0 || pending !== null;
  const suggestions = assistantOn ? [
    { icon: Activity, label: "What changed at our competitors this week?" },
    { icon: TriangleAlert, label: "Are any of our pages failing or stale?" },
    { icon: Gauge, label: "How many checks do we have left this cycle?" },
  ] : [];

  const composer = (
    <Composer
      boxRef={box} value={input} onChange={setInput} onSend={() => send(input)} busy={pending !== null}
      label={assistantOn ? "Ask about your checks, or paste a pricing link, name or text" : "Pricing link, competitor name or pricing text"}
      placeholder="Which page do you want to check today?"
    />
  );

  if (!started) {
    return (
      // Claude-style start screen: the greeting and composer sit about a third
      // of the way down the viewport, suggestions tuck under the composer and
      // recent checks follow. One 720px column, centred in the space beside the
      // sidebar, so it stays centred when the sidebar collapses.
      <div className="mx-auto flex w-full max-w-[720px] flex-col pb-8 pt-8 tablet:pt-[14vh] desk:pt-[clamp(3rem,30vh,22rem)]">
        <div className="grid justify-items-center gap-2.5 text-center">
          <h1 className="text-[clamp(1.9rem,3.2vw,2.6rem)] font-bold leading-[1.15] tracking-[-0.055em] [text-wrap:balance]">
            {firstName ? <>How can I help, <em>{firstName}</em>?</> : "How can I help?"}
          </h1>
          <p className="max-w-[540px] text-[0.98rem] text-steel [text-wrap:pretty]">
            {assistantOn
              ? "Ask about your competitors, watched pages, checks and changes. Paste a pricing link or pricing text to see a competitor's plans right away."
              : "Paste a competitor's pricing page link, type their name, or paste the pricing text. You'll see their plans right away."}
          </p>
        </div>
        <div className="mt-7">{composer}</div>
        <ul className="mt-3 grid gap-0.5" aria-label="Suggestions">
          {suggestions.map(({ icon: Icon, label }) => (
            <li key={label}>
              <button type="button" onClick={() => send(label)}
                className="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[0.95rem] text-steel hover:bg-card hover:text-foreground">
                <Icon aria-hidden className="size-[18px] shrink-0 text-cobalt" /> {label}
              </button>
            </li>
          ))}
          <li>
            <button type="button" onClick={() => send(SAMPLE_INPUT)}
              className="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[0.95rem] text-steel hover:bg-card hover:text-foreground">
              <Sparkles aria-hidden className="size-[18px] shrink-0 text-cobalt" /> Try a sample pricing page
            </button>
          </li>
        </ul>
        <div className="mt-10 desk:mt-12"><RecentChecks orgId={orgId} /></div>
      </div>
    );
  }

  return (
    <div className="mx-auto grid w-full max-w-[860px] gap-6">
      <div className="flex items-center gap-3">
        <h1 className="text-[1.25rem] font-bold tracking-[-0.045em]">Assistant</h1>
        <Button variant="outline" size="sm" disabled={pending !== null}
          onClick={() => { setEntries([]); setInput(""); requestAnimationFrame(() => box.current?.focus()); }}>
          <Plus aria-hidden /> New chat
        </Button>
      </div>

      <section aria-label="Conversation" aria-live="polite" className="grid gap-6">
        {entries.map((e) => {
          switch (e.kind) {
            case "user":
              return (
                <div key={e.id} className="ml-auto max-w-[min(620px,88%)] whitespace-pre-wrap rounded-[18px] rounded-br-md bg-select px-4 py-2.5 text-select-ink [overflow-wrap:anywhere]">
                  {e.text.length > 600 ? `${e.text.slice(0, 600)}…` : e.text}
                </div>
              );
            case "reply":
              return (
                <AssistantRow key={e.id}>
                  <Markdown text={e.text} />
                  {e.analyses.map((a, i) => (
                    <Result key={i} analysis={a} typedName={null} orgId={orgId} role={role} readOnly={readOnly}
                      onChoose={(site) => runAnalysis(site, a.competitor_name)} onPasteInstead={pasteInstead} />
                  ))}
                </AssistantRow>
              );
            case "analysis":
              return (
                <AssistantRow key={e.id}>
                  <Result analysis={e.analysis} typedName={e.typedName} orgId={orgId} role={role} readOnly={readOnly}
                    onChoose={(site) => runAnalysis(site, e.analysis.competitor_name)} onPasteInstead={pasteInstead} />
                </AssistantRow>
              );
            case "error":
              return <AssistantRow key={e.id}><ErrorBlock error={e.error} onRetry={e.retry} /></AssistantRow>;
          }
        })}
        {pending && (
          <AssistantRow>
            <p role="status" className="flex items-center gap-2.5 text-steel">
              <Loader2 aria-hidden className="size-4 animate-spin text-cobalt" />
              {pending === "analyze" ? "Reading the pricing… a link or name can take up to 25 seconds." : "Looking through your workspace…"}
            </p>
          </AssistantRow>
        )}
        <div ref={end} />
      </section>

      <div className="sticky bottom-0 z-[1] -mx-2 bg-gradient-to-t from-muted via-muted to-transparent px-2 pb-4 pt-6">
        {composer}
      </div>
    </div>
  );
}

function AssistantRow({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[32px_minmax(0,1fr)] items-start gap-3">
      <span aria-hidden className="mt-0.5 grid size-8 place-items-center rounded-full border border-line bg-card">
        <Sparkles className="size-4 text-cobalt" />
      </span>
      <div className="grid min-w-0 gap-4">{children}</div>
    </div>
  );
}

function Composer({ boxRef, value, onChange, onSend, busy, placeholder, label }: {
  boxRef: React.RefObject<HTMLTextAreaElement | null>; value: string; onChange: (v: string) => void;
  onSend: () => void; busy: boolean; placeholder: string; label: string;
}) {
  // Grow with the text, up to about eight lines.
  React.useLayoutEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [value, boxRef]);

  return (
    <form onSubmit={(e) => { e.preventDefault(); onSend(); }}
      className="rounded-[22px] border border-line bg-card p-2 shadow-soft focus-within:border-cobalt">
      <label htmlFor="analyze-input" className="sr-only">{label}</label>
      <textarea id="analyze-input" ref={boxRef} value={value} rows={1} maxLength={200_000} autoComplete="off"
        spellCheck={false} placeholder={placeholder} autoFocus
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); onSend(); }
        }}
        className="block max-h-[220px] min-h-[52px] w-full resize-none bg-transparent px-3 pt-3 text-[1rem] leading-[1.5] text-foreground outline-none placeholder:text-steel" />
      <div className="flex items-center justify-end gap-3 px-2 pb-1 pt-1">
        <button type="submit" disabled={!value.trim() || busy} aria-label="Send"
          className={cn("grid size-9 shrink-0 place-items-center rounded-full bg-cobalt text-primary-foreground transition-opacity",
            "disabled:cursor-not-allowed disabled:opacity-40")}>
          {busy ? <Loader2 aria-hidden className="size-4 animate-spin" /> : <ArrowUp aria-hidden className="size-[18px]" />}
        </button>
      </div>
    </form>
  );
}
