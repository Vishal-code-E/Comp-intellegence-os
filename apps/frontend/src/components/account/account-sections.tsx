"use client";
import * as React from "react";
import { toast } from "sonner";
import type { Schemas } from "@/lib/api/client";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/input";
import { explainError } from "@/lib/explain";
import {
  downloadAccountExport, useChangePassword, useDeleteAccount, useDeleteWorkspace, useMembers, useTransferOwnership,
} from "@/lib/queries";

function ErrorAlert({ error }: { error: unknown }) {
  if (!error) return null;
  const x = explainError(error);
  return <Alert tone="danger" title={x.title}>{x.detail}</Alert>;
}

/** Change the password, or set one on an account that only uses Google or Microsoft. */
export function PasswordDialog({ hasPassword, open, onOpenChange }: {
  hasPassword: boolean; open: boolean; onOpenChange: (open: boolean) => void;
}) {
  const change = useChangePassword();
  const [current, setCurrent] = React.useState("");
  const [next, setNext] = React.useState("");
  const tooShort = next.length > 0 && next.length < 12;
  React.useEffect(() => { if (!open) { setCurrent(""); setNext(""); change.reset(); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={hasPassword ? "Change password" : "Set a password"}
        description="You stay signed in here; other devices are signed out.">
        <form className="grid gap-4" noValidate onSubmit={(e) => {
          e.preventDefault();
          if (tooShort || !next) return;
          change.mutate({ current_password: hasPassword ? current : null, new_password: next }, {
            onSuccess: () => { toast.success("Password saved"); onOpenChange(false); },
          });
        }}>
          {hasPassword && (
            <Field label="Current password" htmlFor="current-password">
              <Input id="current-password" type="password" autoComplete="current-password" required value={current}
                onChange={(e) => setCurrent(e.target.value)} />
            </Field>
          )}
          <Field label="New password" htmlFor="new-password" hint="At least 12 characters." error={tooShort ? "Use at least 12 characters." : null}>
            <Input id="new-password" type="password" autoComplete="new-password" required minLength={12} aria-invalid={tooShort}
              value={next} onChange={(e) => setNext(e.target.value)} />
          </Field>
          <ErrorAlert error={change.error} />
          <div className="flex justify-end gap-3">
            <DialogClose asChild><Button type="button" variant="outline">Cancel</Button></DialogClose>
            <Button type="submit" disabled={change.isPending || !next || (hasPassword && !current)}>{change.isPending ? "Saving…" : "Save password"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Download personal data and delete the account. */
export function AccountDataActions({ me }: { me: Schemas["MeOut"] }) {
  const remove = useDeleteAccount();
  const [open, setOpen] = React.useState(false);
  const [exporting, setExporting] = React.useState(false);
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  return (
    <>
      <div className="flex flex-wrap gap-3">
        <Button variant="outline" disabled={exporting} onClick={async () => {
          setExporting(true);
          try { await downloadAccountExport(); } catch (e) { const x = explainError(e); toast.error(x.title, { description: x.detail }); }
          setExporting(false);
        }}>{exporting ? "Preparing…" : "Download my data"}</Button>
        <Button variant="danger" onClick={() => setOpen(true)}>Delete my account</Button>
      </div>
      <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) remove.reset(); }}>
        <DialogContent title="Delete your account?"
          description="Your email, name, password and sign-in links are erased, and you leave every workspace. Workspaces where you are the only member are deleted too. This can't be undone.">
          <form className="grid gap-4" noValidate onSubmit={(e) => {
            e.preventDefault();
            remove.mutate({ confirm_email: email, password: me.has_password ? password : null }, {
              onSuccess: () => window.location.assign("/?account=deleted"),
            });
          }}>
            <Field label={`Type ${me.email} to confirm`} htmlFor="confirm-email">
              <Input id="confirm-email" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            {me.has_password && (
              <Field label="Password" htmlFor="delete-password">
                <Input id="delete-password" type="password" autoComplete="current-password" value={password}
                  onChange={(e) => setPassword(e.target.value)} />
              </Field>
            )}
            <ErrorAlert error={remove.error} />
            <div className="flex justify-end gap-3">
              <DialogClose asChild><Button type="button" variant="outline">Cancel</Button></DialogClose>
              <Button type="submit" variant="destructive"
                disabled={remove.isPending || email.trim().toLowerCase() !== me.email || (me.has_password && !password)}>
                {remove.isPending ? "Deleting…" : "Delete account"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}

/** Owner only: delete the workspace. */
export function DeleteWorkspaceAction({ orgId, orgName }: { orgId: string; orgName: string }) {
  const remove = useDeleteWorkspace(orgId);
  const [open, setOpen] = React.useState(false);
  const [name, setName] = React.useState("");
  return (
    <>
      <Button variant="danger" className="justify-self-start" onClick={() => setOpen(true)}>Delete {orgName}</Button>
      <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) { remove.reset(); setName(""); } }}>
        <DialogContent title={`Delete ${orgName}?`}
          description="Checks stop, every member loses access and pending invitations are revoked. Cancel any paid subscription in Billing first. This can't be undone.">
          <form className="grid gap-4" noValidate onSubmit={(e) => {
            e.preventDefault();
            remove.mutate(name, { onSuccess: () => window.location.assign("/app") });
          }}>
            <Field label={`Type ${orgName} to confirm`} htmlFor="confirm-ws">
              <Input id="confirm-ws" autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <ErrorAlert error={remove.error} />
            <div className="flex justify-end gap-3">
              <DialogClose asChild><Button type="button" variant="outline">Cancel</Button></DialogClose>
              <Button type="submit" variant="destructive" disabled={remove.isPending || name.trim() !== orgName}>
                {remove.isPending ? "Deleting…" : "Delete workspace"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}

/** Owner only: hand ownership to another active member and become an admin. */
export function TransferOwnershipAction({ orgId, myId }: { orgId: string; myId: string }) {
  const members = useMembers(orgId);
  const transfer = useTransferOwnership(orgId);
  const [userId, setUserId] = React.useState("");
  const candidates = (members.data ?? []).filter((m) => m.status === "active" && m.user_id !== myId);
  if (!candidates.length) return <p className="text-[0.9rem] text-steel">Invite a teammate first to hand ownership to them.</p>;
  return (
    <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => {
      e.preventDefault();
      if (userId) transfer.mutate(userId, { onSuccess: () => toast.success("Ownership transferred. You're now an admin.") });
    }}>
      <Field label="Make this member the owner" htmlFor="new-owner" className="min-w-[min(100%,260px)] flex-1">
        <Select id="new-owner" value={userId} onChange={(e) => setUserId(e.target.value)}>
          <option value="">Choose a member</option>
          {candidates.map((m) => <option key={m.user_id} value={m.user_id}>{m.display_name ? `${m.display_name} (${m.email})` : m.email}</option>)}
        </Select>
      </Field>
      <Button type="submit" variant="outline" disabled={!userId || transfer.isPending}>{transfer.isPending ? "Transferring…" : "Transfer ownership"}</Button>
      <div className="basis-full"><ErrorAlert error={transfer.error} /></div>
    </form>
  );
}
