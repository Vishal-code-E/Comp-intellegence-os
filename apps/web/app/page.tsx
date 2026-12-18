"use client";

// One box: paste a pricing link, type a competitor name, or paste the pricing
// text. We analyze it, show the plans, and offer to track the page from there.
import { useState } from "react";

type Plan = {
  name: string;
  price: string;
  kind: "amount" | "free" | "contact_sales";
  trial_days: number | null;
  confidence: number;
};

type Analysis = {
  input_kind: "url" | "name" | "html" | "text" | "invalid";
  status: "complete" | "partial" | "empty" | "blocked" | "not_found" | "invalid";
  message: string;
  source_url: string | null;
  can_track: boolean;
  plans: Plan[];
  highlights: string[];
  warnings: string[];
  tried_urls: string[];
};

const SAMPLE = "Starter\nFree\n\nTeam\n$12 per user / month\n14-day free trial\n\nEnterprise\nContact sales";
const KIND_LABEL: Record<string, string> = {
  url: "Read from the page",
  name: "Found by name",
  html: "From pasted page code",
  text: "From pasted text",
};

export default function Home() {
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Analysis | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [track, setTrack] = useState<{ busy: boolean; message?: string; ok?: boolean }>({ busy: false });

  async function analyze(e?: React.FormEvent) {
    e?.preventDefault();
    if (!input.trim() || busy) return;
    setBusy(true);
    setError(null);
    setResult(null);
    setTrack({ busy: false });
    try {
      const res = await fetch("/api/analyze", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ input }),
      });
      const body = await res.json();
      if (!res.ok) setError(body.message ?? body.detail ?? "Something went wrong. Try again.");
      else setResult(body);
    } catch {
      setError("Couldn't reach the analysis service.");
    } finally {
      setBusy(false);
    }
  }

  async function startTracking() {
    if (!result?.source_url) return;
    setTrack({ busy: true });
    try {
      const res = await fetch("/api/track", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ url: result.source_url }),
      });
      const body = await res.json();
      setTrack({ busy: false, ok: res.ok && body.tracking, message: body.message });
    } catch {
      setTrack({ busy: false, ok: false, message: "Couldn't start tracking. Try again." });
    }
  }

  function reset() {
    setInput("");
    setResult(null);
    setError(null);
    setTrack({ busy: false });
  }

  return (
    <main style={s.main}>
      <header style={s.header}>
        <h1 style={s.h1}>What are your competitors charging?</h1>
        <p style={s.sub}>
          Paste a pricing page link, type a competitor&apos;s name, or paste the pricing text. We&apos;ll do the rest.
        </p>
      </header>

      <form onSubmit={analyze} style={s.form}>
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !input.includes("\n")) analyze(e);
          }}
          placeholder="e.g. acme.com/pricing, “Acme”, or paste the plans and prices"
          rows={input.includes("\n") ? 8 : 2}
          style={s.textarea}
          autoFocus
          aria-label="Competitor link, name or pricing text"
        />
        <div style={s.row}>
          <span style={s.hint}>
            Press Enter to analyze ·{" "}
            <button type="button" style={s.chip} onClick={() => setInput(SAMPLE)}>
              Try a sample
            </button>
          </span>
          <button type="submit" disabled={busy || !input.trim()} style={s.primary}>
            {busy ? "Analyzing…" : "Analyze"}
          </button>
        </div>
      </form>

      {error && <p style={s.error}>{error}</p>}

      {result && (
        <section style={s.card}>
          <p style={s.meta}>
            {KIND_LABEL[result.input_kind] ?? ""}
            {result.source_url && (
              <>
                {" · "}
                <a href={result.source_url} target="_blank" rel="noreferrer">
                  {result.source_url}
                </a>
              </>
            )}
          </p>
          <h2 style={s.h2}>{result.message}</h2>

          {result.highlights.length > 0 && (
            <ul style={s.highlights}>
              {result.highlights.map((h) => (
                <li key={h}>{h}</li>
              ))}
            </ul>
          )}

          {result.plans.length > 0 && (
            <div style={s.grid}>
              {result.plans.map((p) => (
                <div key={p.name + p.price} style={s.plan}>
                  <div style={s.planName}>{p.name}</div>
                  <div style={s.planPrice}>{p.price}</div>
                  {p.trial_days && <div style={s.planNote}>{p.trial_days}-day trial</div>}
                  {p.confidence < 0.7 && <div style={s.planNote}>Low confidence, double-check</div>}
                </div>
              ))}
            </div>
          )}

          <div style={s.next}>
            {result.can_track && !track.ok && (
              <button onClick={startTracking} disabled={track.busy} style={s.primary}>
                {track.busy ? "Starting…" : "Track price changes"}
              </button>
            )}
            {!result.can_track && result.plans.length > 0 && (
              <span style={s.hint}>Paste the page link instead to track changes over time.</span>
            )}
            <button onClick={reset} style={s.secondary}>
              Analyze another
            </button>
            <a href="/sources" style={s.link}>
              See tracked pages
            </a>
          </div>
          {track.message && <p style={track.ok ? s.ok : s.error}>{track.message}</p>}

          {result.warnings.length > 0 && (
            <details style={s.details}>
              <summary>Details</summary>
              <ul>
                {result.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </details>
          )}
        </section>
      )}
    </main>
  );
}

const s: Record<string, React.CSSProperties> = {
  main: { maxWidth: 760, margin: "6vh auto", padding: "0 1rem", color: "#111" },
  header: { textAlign: "center", marginBottom: "1.5rem" },
  h1: { fontSize: "2rem", margin: "0 0 .5rem" },
  sub: { color: "#555", margin: 0 },
  form: { border: "1px solid #ddd", borderRadius: 12, padding: ".75rem", boxShadow: "0 1px 4px #0001" },
  textarea: {
    width: "100%", border: "none", outline: "none", resize: "vertical", fontSize: "1.05rem",
    fontFamily: "inherit", boxSizing: "border-box",
  },
  row: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: ".5rem", flexWrap: "wrap" },
  hint: { color: "#666", fontSize: ".9rem" },
  chip: {
    border: "1px solid #e3e3e3", background: "#fafafa", borderRadius: 999, padding: ".2rem .6rem",
    marginRight: ".4rem", cursor: "pointer", fontSize: ".85rem", color: "#444",
  },
  primary: {
    background: "#111", color: "#fff", border: "none", borderRadius: 8, padding: ".55rem 1.1rem",
    fontSize: "1rem", cursor: "pointer",
  },
  secondary: {
    background: "#fff", color: "#111", border: "1px solid #ccc", borderRadius: 8, padding: ".55rem 1.1rem",
    fontSize: "1rem", cursor: "pointer",
  },
  card: { marginTop: "1.5rem", border: "1px solid #eee", borderRadius: 12, padding: "1.25rem" },
  meta: { color: "#777", fontSize: ".85rem", margin: 0, wordBreak: "break-all" },
  h2: { fontSize: "1.25rem", margin: ".4rem 0 .8rem" },
  highlights: { margin: "0 0 1rem", paddingLeft: "1.2rem", lineHeight: 1.6 },
  grid: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(160px, 1fr))", gap: ".75rem" },
  plan: { border: "1px solid #e5e5e5", borderRadius: 10, padding: ".8rem" },
  planName: { fontWeight: 600 },
  planPrice: { fontSize: "1.1rem", marginTop: ".25rem" },
  planNote: { color: "#8a6d00", fontSize: ".8rem", marginTop: ".3rem" },
  next: { display: "flex", gap: ".6rem", alignItems: "center", marginTop: "1.25rem", flexWrap: "wrap" },
  link: { color: "#555", fontSize: ".9rem", marginLeft: "auto" },
  ok: { color: "#176b2c", marginTop: ".75rem" },
  error: { color: "#b00020", marginTop: ".75rem" },
  details: { marginTop: "1rem", color: "#666", fontSize: ".85rem" },
};
