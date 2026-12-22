import { comparableUrl, prepareCandidates, reasonText, relevance, roughChecks } from "../discovery";

describe("discovery selection", () => {
  it("compares URLs without case, fragment or trailing slash", () => {
    expect(comparableUrl("https://Acme.Example/pricing/#plans")).toBe("https://acme.example/pricing");
    expect(comparableUrl("https://acme.example")).toBe("https://acme.example/");
  });

  it("dedupes, orders pricing first, and marks watched pages per type", () => {
    const out = prepareCandidates([
      { url: "https://acme.example/changelog", page_type: "changelog", score: 90, reason: "navigation link" },
      { url: "https://acme.example/pricing", page_type: "pricing", score: 50, reason: "homepage link" },
      { url: "https://acme.example/pricing/", page_type: "pricing", score: 70, reason: "navigation link" },
      { url: "https://acme.example/plans", page_type: "pricing", score: 40, reason: "common path" },
      { url: "https://acme.example/plans", page_type: "product", score: 30, reason: "common path" },
    ], [{ url: "https://ACME.example/plans#x", page_type: "pricing" }]);
    expect(out.map((c) => [c.url, c.state])).toEqual([
      ["https://acme.example/pricing/", "selectable"],
      ["https://acme.example/plans", "watched"],
      ["https://acme.example/plans", "selectable"],
      ["https://acme.example/changelog", "selectable"],
    ]);
  });

  it("explains relevance and reasons in words", () => {
    expect(relevance(90)).toBe("High");
    expect(relevance(50)).toBe("Medium");
    expect(relevance(20)).toBe("Low");
    expect(reasonText("navigation link, matching page title or heading")).toBe("Navigation link · matching page title or heading");
    expect(reasonText("")).toBe("Suggested by discovery");
  });

  it("estimates checks per cycle", () => {
    expect(roughChecks(2, 86_400)).toBe(60);
    expect(roughChecks(1, 43_200, 30)).toBe(60);
  });
});
