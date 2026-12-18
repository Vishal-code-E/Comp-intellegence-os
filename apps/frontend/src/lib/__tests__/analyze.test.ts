import { describe, expect, it } from "vitest";
import { matchCompetitor, SAMPLE_INPUT, siteKey, siteLabel } from "../analyze";

const competitor = (id: string, website: string | null, status: "active" | "archived" = "active") =>
  ({ id, name: id, website, status, created_at: "2026-12-01T00:00:00Z" });

describe("siteKey", () => {
  it("ignores scheme, www, path and case", () => {
    expect(siteKey("https://www.Acme.com/pricing?x=1")).toBe("acme.com");
    expect(siteKey("http://acme.com")).toBe("acme.com");
    expect(siteKey("acme.com/")).toBe("acme.com");
  });
  it("keeps a non-default port and rejects non-addresses", () => {
    expect(siteKey("http://127.0.0.1:8910/acme/pricing")).toBe("127.0.0.1:8910");
    expect(siteKey("https://acme.com:443/")).toBe("acme.com");
    expect(siteKey("")).toBeNull();
    expect(siteKey(null)).toBeNull();
    expect(siteKey("not a url at all")).toBeNull();
  });
});

describe("matchCompetitor", () => {
  const list = [competitor("old", "https://acme.com", "archived"), competitor("acme", "https://www.acme.com/"),
    competitor("none", null)];
  it("reuses an active competitor on the same site", () => {
    expect(matchCompetitor(list, "https://acme.com")?.id).toBe("acme");
  });
  it("never matches archived competitors, other sites or missing websites", () => {
    expect(matchCompetitor([list[0]], "https://acme.com")).toBeNull();
    expect(matchCompetitor(list, "https://acme.io")).toBeNull();
    expect(matchCompetitor(list, null)).toBeNull();
  });
});

describe("analyze helpers", () => {
  it("labels candidate sites by host", () => {
    expect(siteLabel("https://acme.io")).toBe("acme.io");
  });
  it("ships a sample with several priced plans", () => {
    expect(SAMPLE_INPUT).toMatch(/\$12 per user/);
    expect(SAMPLE_INPUT.split("\n\n")).toHaveLength(4);
  });
});
