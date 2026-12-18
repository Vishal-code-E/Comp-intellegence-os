import { ROLE_LABEL, type Role } from "@/lib/roles";
import { Badge } from "../ui/badge";

export function RoleBadge({ role, readOnly }: { role: Role; readOnly?: boolean }) {
  return (
    <Badge tone={readOnly ? "warning" : "info"} data-testid="role-badge" className="max-tiny:hidden">
      <span><span className="sr-only">Your role: </span>{ROLE_LABEL[role]}{readOnly ? " · read-only" : ""}</span>
    </Badge>
  );
}
