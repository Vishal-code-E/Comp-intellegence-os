import { recentWatches } from "@/components/assistant/recent-checks";
import type { Analysis } from "../analyze";
import { type Entry, routeInput, toTurns } from "../assistant";

describe("routeInput", () => {
  it("sends links and pasted pricing to the analyzer", () => {
    for (const text of ["https://acme.com/pricing", "acme.com", "acme.io/pricing", "Pro\n$29 / month", "<div>Pro $29</div>"]) {
      expect(routeInput(text, true)).toBe("analyze");
    }
  });

  it("sends questions and names to the assistant when it is on", () => {
    for (const text of ["What changed this week?", "Acme", "how many checks are left"]) {
      expect(routeInput(text, true)).toBe("assistant");
    }
  });

  it("analyzes everything when the assistant is off", () => {
    expect(routeInput("What changed this week?", false)).toBe("analyze");
    expect(routeInput("Acme", false)).toBe("analyze");
  });
});

const analysis = (over: Partial<Analysis> = {}): Analysis => ({
  input_kind: "text", status: "complete", message: "", source_url: null, website: null, competitor_name: null,
  candidates: [], plans: [{ name: "Pro", price: "$29 / month" } as Analysis["plans"][number]], highlights: [],
  can_track: false, warnings: [], tried_urls: [], ...over,
});

describe("toTurns", () => {
  it("keeps user and assistant turns, notes analyses and drops errors", () => {
    const entries: Entry[] = [
      { id: "1", kind: "user", text: "Pro\n$29 / month" },
      { id: "2", kind: "analysis", analysis: analysis(), typedName: null, input: "Pro\n$29 / month" },
      { id: "3", kind: "user", text: "Is that cheaper than us?" },
      { id: "4", kind: "error", error: new Error("x"), retry: () => {} },
      { id: "5", kind: "reply", text: "I can't see your own pricing.", analyses: [] },
      { id: "6", kind: "user", text: "What changed this week?" },
    ];
    expect(toTurns(entries)).toEqual([
      { role: "user", content: "Pro\n$29 / month" },
      { role: "assistant", content: "[Analyzed the pasted pricing: Pro $29 / month]" },
      { role: "user", content: "Is that cheaper than us?" },
      { role: "assistant", content: "I can't see your own pricing." },
      { role: "user", content: "What changed this week?" },
    ]);
  });

  it("sends at most 40 turns, starting with the user", () => {
    const entries: Entry[] = [];
    for (let i = 0; i < 30; i++) {
      entries.push({ id: `u${i}`, kind: "user", text: `q${i}` }, { id: `r${i}`, kind: "reply", text: `a${i}`, analyses: [] });
    }
    entries.push({ id: "last", kind: "user", text: "final" });
    const turns = toTurns(entries);
    expect(turns.length).toBeLessThanOrEqual(40);
    expect(turns[0].role).toBe("user");
    expect(turns.at(-1)).toEqual({ role: "user", content: "final" });
  });
});

describe("recentWatches", () => {
  const w = (id: string, last: string | null, created = "2026-12-01T00:00:00Z") =>
    ({ id, last_checked_at: last, created_at: created }) as Parameters<typeof recentWatches>[0][number];

  it("orders by last check, never-checked last, and keeps three", () => {
    const list = [w("a", "2026-12-10T00:00:00Z"), w("b", null, "2026-12-19T00:00:00Z"), w("c", "2026-12-19T00:00:00Z"),
      w("d", "2026-12-15T00:00:00Z")];
    expect(recentWatches(list).map((x) => x.id)).toEqual(["c", "d", "a"]);
  });
});
