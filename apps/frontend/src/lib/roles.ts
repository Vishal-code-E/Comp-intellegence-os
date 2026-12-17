import type { Schemas } from "./api/client";

export type Role = Schemas["MemberOut"]["role"];

/** Mirrors the API's role groups (services: comi_api.deps). The API stays the
 * source of truth; this only decides what the UI offers. */
export const PERMISSIONS = {
  manageTeam: ["owner", "admin"],
  manageCompetitors: ["owner", "admin"],
  manageWatches: ["owner", "admin", "analyst"],
  runChecks: ["owner", "admin", "analyst"],
  previewPlanChange: ["owner", "admin"],
  changePlan: ["owner"],
  manageBilling: ["owner"],
} as const satisfies Record<string, readonly Role[]>;

export type Action = keyof typeof PERMISSIONS;

export const ROLE_LABEL: Record<Role, string> = {
  owner: "Owner",
  admin: "Admin",
  analyst: "Analyst",
  viewer: "Viewer",
};

export function can(role: Role | null | undefined, action: Action, readOnly = false): boolean {
  if (!role || readOnly) return false;
  return (PERMISSIONS[action] as readonly Role[]).includes(role);
}

export function requiredRoles(action: Action): string {
  const roles = PERMISSIONS[action].map((r) => ROLE_LABEL[r]);
  return roles.length === 1 ? roles[0] : `${roles.slice(0, -1).join(", ")} or ${roles[roles.length - 1]}`;
}

/** Whom an actor may remove or re-role (Owner: anyone but owners; Admin: analysts and viewers). */
export function canManageMember(actor: Role, target: Role): boolean {
  if (target === "owner") return false;
  if (actor === "owner") return true;
  return actor === "admin" && (target === "analyst" || target === "viewer");
}
