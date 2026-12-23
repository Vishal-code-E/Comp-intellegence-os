import { globSync } from "node:fs";
import path from "node:path";
import { expectsSignedOut } from "@/components/providers";

const APP = path.resolve(__dirname, "../../app");
const routes = (group: string) => globSync(`${group}/**/page.tsx`, { cwd: APP })
  .map((f) => `/${path.dirname(f).split(path.sep).filter((p) => !p.startsWith("(")).join("/")}`.replace(/\/\.?$/, "") || "/");

describe("signed-out visitors", () => {
  // A page missing from the list sends them to sign in, e.g. from an emailed reset link.
  it("can stay on every marketing and account page", () => {
    const open = [...routes("(auth)"), ...routes("(marketing)")];
    expect(open).toEqual(expect.arrayContaining(["/", "/reset-password", "/terms", "/invites/accept"]));
    expect(open.filter((r) => !expectsSignedOut(r))).toEqual([]);
  });

  it("are sent to sign in from the app", () => {
    for (const r of ["/app", "/orgs/1/feed", "/onboarding", "/admin", "/termsx"]) expect(expectsSignedOut(r)).toBe(false);
  });
});
