"use client";
import * as React from "react";
import type { Role } from "@/lib/roles";

export type OrgCtx = { orgId: string; orgName: string; role: Role; readOnly: boolean };
const Ctx = React.createContext<OrgCtx | null>(null);

export function OrgProvider({ value, children }: { value: OrgCtx; children: React.ReactNode }) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useOrgCtx(): OrgCtx {
  const v = React.useContext(Ctx);
  if (!v) throw new Error("useOrgCtx outside an organization route");
  return v;
}
