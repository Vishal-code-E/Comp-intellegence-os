import { ShieldCheck } from "lucide-react";
import { ROLE_LABEL, type Role } from "@/lib/roles";
import { Badge } from "../ui/badge";

export function RoleBadge({ role, readOnly }: { role: Role; readOnly?: boolean }) {
  return (
    <Badge tone={readOnly ? "warning" : "neutral"} data-testid="role-badge">
      <ShieldCheck aria-hidden />
      <span><span className="sr-only">Your role: </span>{ROLE_LABEL[role]}{readOnly ? " · read-only" : ""}</span>
    </Badge>
  );
}
