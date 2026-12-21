import { orgSections, settingsTabs } from "../shell/org-shell";

const labels = (role: Parameters<typeof orgSections>[1]) => orgSections("o1", role).flatMap((s) => s.items.map((i) => i.label));
const tabLabels = (role: Parameters<typeof settingsTabs>[1]) => settingsTabs("o1", role).map((t) => t.label);

describe("workspace navigation", () => {
  it("keeps workspace pages under one Settings entry", () => {
    expect(labels("owner")).toContain("Settings");
    for (const page of ["Team & invites", "Usage", "Billing", "Audit log"]) expect(labels("owner")).not.toContain(page);
    const settings = orgSections("o1", "owner")[1].items[0];
    expect(settings.also).toEqual(expect.arrayContaining(["/orgs/o1/team", "/orgs/o1/usage", "/orgs/o1/billing", "/orgs/o1/audit"]));
  });

  it("shows the audit log tab to Owners and Admins only", () => {
    expect(tabLabels("owner")).toContain("Audit log");
    expect(tabLabels("admin")).toContain("Audit log");
    expect(tabLabels("analyst")).not.toContain("Audit log");
    expect(tabLabels("viewer")).not.toContain("Audit log");
    expect(tabLabels("viewer")).toEqual(["General", "Team & invites", "Usage", "Billing"]);
  });

  it("opens with the Assistant", () => {
    expect(labels("viewer")[0]).toBe("Assistant");
    expect(orgSections("o1", "viewer")[0].items[0].href).toBe("/orgs/o1/analyze");
  });

  it("links every page inside the workspace", () => {
    for (const s of orgSections("o1", "owner")) for (const i of s.items) expect(i.href.startsWith("/orgs/o1/")).toBe(true);
    for (const t of settingsTabs("o1", "owner")) expect(t.href.startsWith("/orgs/o1/")).toBe(true);
  });
});
