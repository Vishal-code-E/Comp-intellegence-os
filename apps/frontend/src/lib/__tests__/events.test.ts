import { billingUnit, confidenceLabel, donutGradient, eventTitle, hostOf, pageItemText, parseFieldKey, percentChange, planName, priceText } from "../events";

const price = (amount: number, extra: Record<string, unknown> = {}) => ({ amount_minor: amount, currency: "USD", price_kind: "amount", ...extra });

describe("event helpers", () => {
  it("parses field keys, treating '-' as empty", () => {
    expect(parseFieldKey("pro|month|USD|-|seat")).toEqual({ plan: "pro", period: "month", currency: "USD", region: "", unit: "seat" });
    expect(parseFieldKey("")).toEqual({ plan: "", period: "", currency: "", region: "", unit: "" });
  });

  it("names plans from the key unless the server gave a name", () => {
    expect(planName("pro-team|month|USD|-|seat")).toBe("Pro team");
    expect(planName("pro|month|USD|-|seat", "Pro Plus")).toBe("Pro Plus");
    expect(planName("")).toBe("Plan");
  });

  it("describes the billing unit", () => {
    expect(billingUnit("pro|month|USD|-|seat")).toBe("per user / month");
    expect(billingUnit("pro|annual|USD|-|flat")).toBe("per year");
    expect(billingUnit("pro|-|USD|-|-")).toBe("");
  });

  it("formats prices and drops trailing cents", () => {
    expect(priceText(price(3000))).toBe("$30");
    expect(priceText(price(2950))).toBe("$29.50");
    expect(priceText({ price_kind: "free" })).toBe("Free");
    expect(priceText({ price_kind: "contact" })).toBe("Contact sales");
    expect(priceText(null)).toBe("—");
  });

  it("computes percentage change only when both amounts exist", () => {
    expect(percentChange(price(2500), price(3000))).toBe(20);
    expect(percentChange(price(2000), price(1500))).toBe(-25);
    expect(percentChange(price(0), price(1500))).toBeNull();
    expect(percentChange(null, price(1500))).toBeNull();
  });

  it("writes event headlines", () => {
    const key = "pro|month|USD|-|seat";
    expect(eventTitle({ event_type: "price_increase", field_key: key, old_value: price(2500), new_value: price(3000) })).toBe("Pro plan increased by 20%");
    expect(eventTitle({ event_type: "price_decrease", field_key: key, old_value: price(2000), new_value: price(1500) })).toBe("Pro plan decreased by 25%");
    expect(eventTitle({ event_type: "plan_added", field_key: "team|month|USD|-|seat", old_value: null, new_value: price(1200) })).toBe("Team plan added");
    expect(eventTitle({ event_type: "trial_change", field_key: key, old_value: { trial_days: 14 }, new_value: { trial_days: 7 } }))
      .toBe("Pro trial changed from 14 to 7 days");
    expect(eventTitle({ event_type: "packaging_change", field_key: key, old_value: null, new_value: null })).toBe("Pro: packaging change");
  });

  it("labels confidence in words", () => {
    expect(confidenceLabel(0.95)).toBe("95% high confidence");
    expect(confidenceLabel(0.75)).toBe("75% medium confidence");
    expect(confidenceLabel(0.5)).toBe("50% low confidence");
  });

  it("shortens URLs to host and path", () => {
    expect(hostOf("https://acme.example/pricing")).toBe("acme.example/pricing");
    expect(hostOf("https://acme.example/")).toBe("acme.example");
    expect(hostOf("not a url")).toBe("not a url");
  });

  it("builds an empty donut when there are no counts", () => {
    expect(donutGradient([])).toBe("conic-gradient(var(--line) 0 100%)");
    expect(donutGradient([{ color: "#000", count: 1 }, { color: "#fff", count: 3 }])).toBe("conic-gradient(#000 0.00% 25.00%, #fff 25.00% 100.00%)");
  });
});

describe("release and product page events", () => {
  const section = (title: string, summary: string) => ({ kind: "section", title, summary });
  const title = (event_type: "release" | "feature_change", old_value: object | null, new_value: object | null) =>
    eventTitle({ event_type, field_key: "sso|2026-12-01", old_value, new_value } as Parameters<typeof eventTitle>[0]);

  it("names the entry or section", () => {
    expect(title("release", null, { kind: "release", title: "SSO", date: "2026-12-01" })).toBe("Released: SSO");
    expect(title("feature_change", null, section("Boards", "x"))).toBe("Added: Boards");
    expect(title("feature_change", section("Boards", "x"), null)).toBe("Removed: Boards");
    expect(title("feature_change", section("Boards", "x"), section("Boards", "y"))).toBe("Updated: Boards");
    expect(title("feature_change", { kind: "page" }, { kind: "page" })).toBe("Product page reworked");
  });

  it("shows text instead of a price", () => {
    expect(pageItemText(section("Boards", "Plan work."))).toEqual({ title: "Boards", detail: "Plan work." });
    expect(pageItemText({ kind: "release", title: "SSO", date: "2026-12-01" })).toEqual({ title: "SSO", detail: "Dated 2026-12-01" });
    expect(pageItemText({ kind: "page", sections: 12, added: ["A", "B"] })).toEqual({ title: "12 sections", detail: "New: A, B" });
    expect(pageItemText(null)).toBeNull();
  });
});
