import { auditSentence } from "../audit";

describe("auditSentence", () => {
  it("describes common actions in plain words", () => {
    expect(auditSentence("invite.created", { email: "sam@example.com", role: "analyst" })).toBe("invited sam@example.com as analyst");
    expect(auditSentence("org.renamed", { name: "New", previous: "Old" })).toBe("renamed the workspace from “Old” to “New”");
    expect(auditSentence("watch.created", { url: "https://acme.example/pricing" })).toBe("started monitoring https://acme.example/pricing");
    expect(auditSentence("billing.addon_requested", { addon: "extra_seat", quantity: 2 })).toBe("requested an add-on 2 × extra seat");
  });

  it("falls back to the action name", () => {
    expect(auditSentence("auth.login", {})).toBe("auth login");
  });
});
