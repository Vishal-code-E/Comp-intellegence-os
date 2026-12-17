"use client";
import * as React from "react";
import { type Action, can, requiredRoles, type Role } from "@/lib/roles";
import { Button, type ButtonProps } from "./ui/button";

type GateProps = { role: Role | null | undefined; action: Action; readOnly?: boolean };

/** Renders children only when the role may perform the action. */
export function RoleGate({ role, action, readOnly, children, fallback = null }: GateProps & {
  children: React.ReactNode; fallback?: React.ReactNode;
}) {
  return <>{can(role, action, readOnly) ? children : fallback}</>;
}

/** A button that stays visible but disabled (with the reason) when the role
 * can't act, so people see what exists and who can do it. */
export function GatedButton({ role, action, readOnly, children, disabled, disabledReason, ...props }: GateProps & ButtonProps & {
  disabledReason?: string | null;
}) {
  const id = React.useId();
  const allowed = can(role, action, readOnly);
  const reason = !allowed
    ? readOnly ? "Your membership is read-only." : `Requires the ${requiredRoles(action)} role.`
    : disabled ? disabledReason ?? null : null;
  return (
    <span className="inline-flex flex-col">
      <Button {...props} disabled={!allowed || disabled} aria-describedby={reason ? id : undefined}
        title={reason ?? undefined} data-gated={!allowed ? "role" : undefined}>
        {children}
      </Button>
      {reason && <span id={id} className="sr-only">{reason}</span>}
    </span>
  );
}
