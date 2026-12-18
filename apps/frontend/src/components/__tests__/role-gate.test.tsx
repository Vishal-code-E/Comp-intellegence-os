import { fireEvent, render, screen } from "@testing-library/react";
import { canManageMember, can, type Role } from "@/lib/roles";
import { GatedButton, RoleGate } from "../role-gate";

const ROLES: Role[] = ["owner", "admin", "analyst", "viewer"];

describe("permission matrix (mirrors the API's role groups)", () => {
  const matrix = {
    manageTeam: ["owner", "admin"],
    manageCompetitors: ["owner", "admin"],
    manageWatches: ["owner", "admin", "analyst"],
    runChecks: ["owner", "admin", "analyst"],
    previewPlanChange: ["owner", "admin"],
    changePlan: ["owner"],
  } as const;
  for (const [action, allowed] of Object.entries(matrix)) {
    it.each(ROLES)(`${action}: %s`, (role) => {
      expect(can(role, action as keyof typeof matrix)).toBe((allowed as readonly Role[]).includes(role));
    });
  }
  it("denies everything to a read-only (suspended) membership", () => {
    for (const action of Object.keys(matrix)) expect(can("owner", action as keyof typeof matrix, true)).toBe(false);
  });
  it("denies everything without a role", () => {
    expect(can(null, "runChecks")).toBe(false);
  });
  it("lets owners manage anyone but owners and admins manage analysts and viewers", () => {
    expect(canManageMember("owner", "admin")).toBe(true);
    expect(canManageMember("owner", "owner")).toBe(false);
    expect(canManageMember("admin", "admin")).toBe(false);
    expect(canManageMember("admin", "viewer")).toBe(true);
    expect(canManageMember("analyst", "viewer")).toBe(false);
  });
});

describe("GatedButton", () => {
  it("is enabled and clickable for a permitted role", () => {
    const onClick = vi.fn();
    render(<GatedButton role="analyst" action="runChecks" onClick={onClick}>Check now</GatedButton>);
    const button = screen.getByRole("button", { name: "Check now" });
    expect(button).toBeEnabled();
    expect(button).not.toHaveAttribute("data-gated");
    fireEvent.click(button);
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("stays visible but disabled for a viewer, and says which role is needed", () => {
    const onClick = vi.fn();
    render(<GatedButton role="viewer" action="runChecks" onClick={onClick}>Check now</GatedButton>);
    const button = screen.getByRole("button", { name: "Check now" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("data-gated", "role");
    expect(button).toHaveAccessibleDescription("Requires the Owner, Admin or Analyst role.");
    fireEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("explains a read-only membership", () => {
    render(<GatedButton role="owner" action="manageTeam" readOnly>Invite</GatedButton>);
    expect(screen.getByRole("button", { name: "Invite" })).toHaveAccessibleDescription("Your membership is read-only.");
  });

  it("shows a non-role reason when the role is allowed but the action isn't available", () => {
    render(<GatedButton role="admin" action="runChecks" disabled disabledReason="No checks left this cycle.">Check now</GatedButton>);
    const button = screen.getByRole("button", { name: "Check now" });
    expect(button).toBeDisabled();
    expect(button).not.toHaveAttribute("data-gated");
    expect(button).toHaveAccessibleDescription("No checks left this cycle.");
  });

  it("restricts plan changes to the owner", () => {
    render(<><GatedButton role="admin" action="changePlan">Schedule A</GatedButton><GatedButton role="owner" action="changePlan">Schedule O</GatedButton></>);
    expect(screen.getByRole("button", { name: "Schedule A" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Schedule O" })).toBeEnabled();
  });
});

describe("RoleGate", () => {
  it.each([["owner", true], ["admin", true], ["analyst", false], ["viewer", false]] as const)(
    "team management for %s is shown: %s", (role, shown) => {
      render(<RoleGate role={role} action="manageTeam" fallback={<p>No access</p>}><button>Send invite</button></RoleGate>);
      expect(screen.queryByRole("button", { name: "Send invite" }) !== null).toBe(shown);
      expect(screen.queryByText("No access") !== null).toBe(!shown);
    });
});

import { expectsSignedOut } from "../providers";

describe("expectsSignedOut", () => {
  it("lets public pages handle a missing session themselves", () => {
    for (const p of ["/", "/login", "/register", "/verify-email", "/invites/accept", "/contact"]) expect(expectsSignedOut(p)).toBe(true);
  });
  it("sends app pages to sign in", () => {
    for (const p of ["/app", "/onboarding", "/orgs/x/feed", "/admin", "/loginx"]) expect(expectsSignedOut(p)).toBe(false);
  });
});
