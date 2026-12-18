import { orgSections } from "../shell/org-shell";

const labels = (role: Parameters<typeof orgSections>[1]) => orgSections("o1", role).flatMap((s) => s.items.map((i) => i.label));

describe("workspace navigation", () => {
  it("shows the audit log to Owners and Admins only", () => {
    expect(labels("owner")).toContain("Audit log");
    expect(labels("admin")).toContain("Audit log");
    expect(labels("analyst")).not.toContain("Audit log");
    expect(labels("viewer")).not.toContain("Audit log");
  });

  it("opens with Analyze", () => {
    expect(labels("viewer")[0]).toBe("Analyze");
    expect(orgSections("o1", "viewer")[0].items[0].href).toBe("/orgs/o1/analyze");
  });

  it("links every page inside the workspace", () => {
    for (const s of orgSections("o1", "owner")) for (const i of s.items) expect(i.href.startsWith("/orgs/o1/")).toBe(true);
  });
});
