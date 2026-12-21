"use client";
import { MailPlus, UserMinus, X } from "lucide-react";
import * as React from "react";
import { toast } from "sonner";
import { GatedButton, RoleGate } from "@/components/role-gate";
import { EmptyBlock, QueryState } from "@/components/query-state";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/input";
import { Table, TBody, Td, Th, THead } from "@/components/ui/table";
import type { Schemas } from "@/lib/api/client";
import { explainError } from "@/lib/explain";
import { fmtDate } from "@/lib/format";
import { useInvite, useInvites, useMe, useMembers, useRemoveMember, useRevokeInvite, useUpdateMember, useUsage } from "@/lib/queries";
import { can, canManageMember, requiredRoles, ROLE_LABEL, type Role } from "@/lib/roles";

type InvitableRole = Schemas["InviteCreate"]["role"];

function InviteForm({ orgId, actor }: { orgId: string; actor: Role }) {
  const invite = useInvite(orgId);
  const [email, setEmail] = React.useState("");
  const [role, setRole] = React.useState<InvitableRole>("analyst");
  const error = invite.error ? explainError(invite.error) : null;
  const roles: InvitableRole[] = actor === "owner" || actor === "admin" ? ["admin", "analyst", "viewer"] : [];
  return (
    <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => {
      e.preventDefault();
      invite.mutate({ email: email.trim(), role }, {
        onSuccess: () => { toast.success(`Invite created for ${email}`, { description: "The invitation email is queued for delivery. The invite holds a seat until accepted, revoked or expired." }); setEmail(""); },
      });
    }}>
      <div className="min-w-64 flex-1"><Field label="Email" htmlFor="invite-email">
        <Input id="invite-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </Field></div>
      <div className="w-40"><Field label="Role" htmlFor="invite-role">
        <Select id="invite-role" value={role} onChange={(e) => setRole(e.target.value as InvitableRole)}>
          {roles.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
        </Select>
      </Field></div>
      <Button type="submit" disabled={invite.isPending || !email.trim()}><MailPlus aria-hidden /> Invite</Button>
      {error && <Alert tone="danger" title={error.title} className="basis-full">{error.detail}</Alert>}
    </form>
  );
}

function MemberRow({ m, actor, isSelf, readOnly }: { m: Schemas["MemberOut"]; actor: Role; isSelf: boolean; readOnly: boolean }) {
  const { orgId } = useOrgCtx();
  const update = useUpdateMember(orgId);
  const remove = useRemoveMember(orgId);
  const [confirm, setConfirm] = React.useState(false);
  const manageable = !readOnly && !isSelf && canManageMember(actor, m.role);
  return (
    <tr>
      <Td><div className="font-bold">{m.display_name || m.email}{isSelf && <span className="text-steel"> (you)</span>}</div>
        {m.display_name && <div className="text-[0.84rem] text-steel">{m.email}</div>}</Td>
      <Td>
        {manageable && actor === "owner" ? (
          <Select aria-label={`Role for ${m.email}`} className="w-32" value={m.role} disabled={update.isPending}
            onChange={(e) => update.mutate({ userId: m.user_id, body: { role: e.target.value as InvitableRole } })}>
            {(["admin", "analyst", "viewer"] as const).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
          </Select>
        ) : <span>{ROLE_LABEL[m.role]}</span>}
      </Td>
      <Td>
        <Badge tone={m.status === "active" ? "success" : "warning"}>{m.status === "active" ? "Active" : "Suspended"}</Badge>
        {m.status_reason && <p className="mt-1 text-[0.8rem] text-steel">{m.status_reason.startsWith("downgrade:") ? "Suspended by a plan downgrade" : m.status_reason}</p>}
      </Td>
      <Td>{fmtDate(m.joined_at)}</Td>
      <Td>
        <div className="flex flex-wrap gap-1.5">
          {m.status === "suspended" && manageable && (
            <Button size="sm" variant="outline" disabled={update.isPending}
              onClick={() => update.mutate({ userId: m.user_id, body: { status: "active" } })}>Reactivate</Button>
          )}
          {(manageable || isSelf) && m.role !== "owner" && (
            <Button size="sm" variant="ghost" onClick={() => setConfirm(true)}>
              <UserMinus aria-hidden /> {isSelf ? "Leave" : "Remove"}<span className="sr-only"> {m.email}</span>
            </Button>
          )}
        </div>
        <Dialog open={confirm} onOpenChange={setConfirm}>
          <DialogContent title={isSelf ? "Leave this workspace?" : `Remove ${m.email}?`}
            description="Their seat is freed. Their account isn't deleted and they can be invited again.">
            <div className="flex justify-end gap-2">
              <DialogClose asChild><Button variant="outline">Cancel</Button></DialogClose>
              <Button variant="destructive" onClick={() => remove.mutate(m.user_id, {
                onSuccess: () => { setConfirm(false); if (isSelf) window.location.assign("/app"); },
              })}>{isSelf ? "Leave" : "Remove"}</Button>
            </div>
          </DialogContent>
        </Dialog>
      </Td>
    </tr>
  );
}

export default function TeamPage() {
  const { orgId, role, readOnly } = useOrgCtx();
  const me = useMe();
  const members = useMembers(orgId);
  const manage = can(role, "manageTeam", readOnly);
  const invites = useInvites(orgId, manage);
  const usage = useUsage(orgId);
  const revoke = useRevokeInvite(orgId);
  const seats = usage.data?.seats;

  return (
    <>
      <PageHeader title="Team & invites"
        description={seats ? `${seats.used} of ${seats.limit ?? 0} seats used (${seats.members} members, ${seats.pending_invites} pending invites). Owners count as a seat.` : "Members, roles and invites."} />
      <div className="grid gap-[22px]">
        <Card>
          <CardHeader><CardTitle>Invite people</CardTitle>
            <CardDescription>A pending invite reserves a seat until it&apos;s accepted, revoked or expires.</CardDescription></CardHeader>
          <CardContent>
            <RoleGate role={role} action="manageTeam" readOnly={readOnly}
              fallback={<p className="text-steel">Inviting requires the {requiredRoles("manageTeam")} role.</p>}>
              {seats && seats.limit !== null && seats.used >= seats.limit && (
                <Alert tone="warning" title="All seats are in use" className="mb-3">Revoke an invite, remove a member, or add a seat under Billing.</Alert>
              )}
              <InviteForm orgId={orgId} actor={role} />
            </RoleGate>
          </CardContent>
        </Card>

        <section aria-labelledby="members-title" className="grid gap-2">
          <h2 id="members-title" className="text-[1.25rem] font-bold tracking-[-0.045em]">Members</h2>
          <QueryState query={members} loadingLabel="Loading members">
            {(list) => (
              <Table caption="Members">
                <THead><tr><Th>Name</Th><Th>Role</Th><Th>Status</Th><Th>Joined</Th><Th>Actions</Th></tr></THead>
                <TBody>{list.map((m) => <MemberRow key={m.user_id} m={m} actor={role} readOnly={readOnly} isSelf={m.user_id === me.data?.id} />)}</TBody>
              </Table>
            )}
          </QueryState>
        </section>

        {manage && (
          <section aria-labelledby="invites-title" className="grid gap-2">
            <h2 id="invites-title" className="text-[1.25rem] font-bold tracking-[-0.045em]">Pending invites</h2>
            <QueryState query={invites} loadingLabel="Loading invites" isEmpty={(d) => !d.some((i) => i.status === "pending")}
              empty={<EmptyBlock title="No pending invites" />}>
              {(list) => (
                <Table caption="Pending invites">
                  <THead><tr><Th>Email</Th><Th>Role</Th><Th>Expires</Th><Th>Actions</Th></tr></THead>
                  <TBody>
                    {list.filter((i) => i.status === "pending").map((i) => (
                      <tr key={i.id}>
                        <Td>{i.email}</Td><Td>{ROLE_LABEL[i.role]}</Td><Td>{fmtDate(i.expires_at)}</Td>
                        <Td>
                          <GatedButton role={role} action="manageTeam" readOnly={readOnly} size="sm" variant="ghost"
                            disabled={revoke.isPending} aria-label={`Revoke invite for ${i.email}`}
                            onClick={() => revoke.mutate(i.id, { onSuccess: () => toast.success("Invite revoked; its seat is free") })}>
                            <X aria-hidden /> Revoke
                          </GatedButton>
                        </Td>
                      </tr>
                    ))}
                  </TBody>
                </Table>
              )}
            </QueryState>
          </section>
        )}
      </div>
    </>
  );
}
