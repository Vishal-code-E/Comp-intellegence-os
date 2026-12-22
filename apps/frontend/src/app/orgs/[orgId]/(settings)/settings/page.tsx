"use client";
import * as React from "react";
import { toast } from "sonner";
import { AccountDataActions, DeleteWorkspaceAction, PasswordDialog, TransferOwnershipAction } from "@/components/account/account-sections";
import { useOrgCtx } from "@/components/shell/org-context";
import { PageHeader } from "@/components/shell/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/input";
import { explainError } from "@/lib/explain";
import { fmtDate, fmtDateTime } from "@/lib/format";
import {
  useMe, useNotifications, useRemoveMember, useResendVerification, useUpdateNotifications, useUpdateOrg, useUpdateProfile,
} from "@/lib/queries";
import { can, requiredRoles, ROLE_LABEL } from "@/lib/roles";
import { type ThemePref, useTheme } from "@/lib/theme";

const PROVIDER_LABEL: Record<string, string> = { google: "Google", microsoft: "Microsoft", github: "GitHub", password: "Email and password" };

function Section({ id, title, description, children }: { id: string; title: string; description?: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="grid gap-4 rounded-2xl border border-line bg-card p-5 tablet:p-6">
      <div>
        <h2 id={id} className="text-[1.25rem] font-bold tracking-[-0.045em]">{title}</h2>
        {description && <p className="mt-1 text-[0.92rem] text-steel">{description}</p>}
      </div>
      {children}
    </section>
  );
}

const THEMES: { value: ThemePref; label: string; hint: string }[] = [
  { value: "light", label: "Light", hint: "Glacier and white surfaces" },
  { value: "dark", label: "Dark", hint: "Black surfaces with blue accents" },
  { value: "system", label: "System", hint: "Follows your device setting" },
];

/** Theme is a per-browser preference (saved on this device), not a workspace setting. */
function AppearanceSection() {
  const { pref, setPref } = useTheme();
  return (
    <Section id="appearance-title" title="Appearance" description="Saved in this browser. Applies to every workspace you open here.">
      <div role="radiogroup" aria-labelledby="appearance-title" className="grid gap-2.5 tablet:grid-cols-3">
        {THEMES.map((t) => (
          <label key={t.value}
            className="flex cursor-pointer items-start gap-3 rounded-control border border-line p-3.5 hover:bg-hover has-[:checked]:border-selected-line has-[:checked]:bg-selected has-[:focus-visible]:outline has-[:focus-visible]:outline-[3px] has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring">
            <input type="radio" name="theme" value={t.value} checked={pref === t.value} onChange={() => setPref(t.value)}
              className="mt-1 size-4 accent-cobalt" />
            <span className="grid">
              <b className="text-ink">{t.label}</b>
              <span className="text-[0.86rem] text-steel">{t.hint}</span>
            </span>
          </label>
        ))}
      </div>
    </Section>
  );
}

/** The member's own weekly brief email choice for this workspace. */
function BriefEmailSection({ orgId, verified, onError }: { orgId: string; verified: boolean; onError: (e: unknown) => void }) {
  const prefs = useNotifications(orgId);
  const update = useUpdateNotifications(orgId);
  const p = prefs.data;
  if (!p) return null;
  const note = !p.delivery_available ? "Email isn't connected on this server yet, so no briefs are sent. Your choice is saved."
    : !p.weekly_brief ? "You won't get the brief by email. It stays available in the app."
    : !verified ? "Verify your email address to receive it."
    : `Next brief: ${fmtDateTime(p.next_brief_at)}.`;
  return (
    <Section id="brief-email-title" title="Weekly brief by email" description="Last week's confirmed changes, every Monday. Only you are affected by this choice.">
      <label className="flex cursor-pointer items-start gap-3">
        <input type="checkbox" className="mt-1 size-[18px] accent-[var(--blue)]" checked={p.weekly_brief} disabled={update.isPending}
          onChange={(e) => update.mutate({ weekly_brief: e.target.checked }, { onError })} />
        <span className="grid">
          <b className="text-ink">Email me the weekly brief</b>
          <span role="status" className="text-[0.86rem] text-steel">{note}</span>
        </span>
      </label>
    </Section>
  );
}

function NameForm({ id, label, initial, required, disabled, pending, onSave, hint }: {
  id: string; label: string; initial: string; required?: boolean; disabled?: boolean; pending: boolean;
  onSave: (value: string) => void; hint?: string;
}) {
  const [value, setValue] = React.useState(initial);
  React.useEffect(() => setValue(initial), [initial]);
  const changed = value.trim() !== initial;
  return (
    <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); onSave(value.trim()); }}>
      <Field label={label} htmlFor={id} hint={hint} className="min-w-[min(100%,260px)] flex-1">
        <Input id={id} value={value} maxLength={200} required={required} disabled={disabled} onChange={(e) => setValue(e.target.value)} />
      </Field>
      {!disabled && <Button type="submit" disabled={!changed || pending || (required && !value.trim())}>{pending ? "Saving…" : "Save"}</Button>}
    </form>
  );
}

export default function SettingsPage() {
  const { orgId, orgName, role, readOnly } = useOrgCtx();
  const me = useMe();
  const updateOrg = useUpdateOrg(orgId);
  const updateProfile = useUpdateProfile();
  const resend = useResendVerification();
  const leave = useRemoveMember(orgId);
  const [leaving, setLeaving] = React.useState(false);
  const [changingPassword, setChangingPassword] = React.useState(false);
  const canRename = can(role, "manageTeam", readOnly);
  const u = me.data;
  const err = (e: unknown) => { const x = explainError(e); toast.error(x.title, { description: x.detail }); };

  return (
    <>
      <PageHeader title="Settings" description="Workspace details and your account." />
      <Section id="ws-title" title="Workspace" description={`Your role here: ${ROLE_LABEL[role]}.`}>
        <NameForm id="ws-name" label="Workspace name" initial={orgName} required disabled={!canRename} pending={updateOrg.isPending}
          hint={canRename ? undefined : `Renaming requires the ${requiredRoles("manageTeam")} role.`}
          onSave={(name) => updateOrg.mutate({ name }, { onSuccess: () => toast.success("Workspace renamed"), onError: err })} />
      </Section>
      <AppearanceSection />
      <BriefEmailSection orgId={orgId} verified={u?.email_verified ?? true} onError={err} />

      {u && (
        <Section id="profile-title" title="Your profile" description="Shown to teammates in this and your other workspaces.">
          <NameForm id="display-name" label="Display name" initial={u.display_name ?? ""} pending={updateProfile.isPending}
            hint="Leave blank to show your email address."
            onSave={(display_name) => updateProfile.mutate({ display_name }, { onSuccess: () => toast.success("Profile saved"), onError: err })} />
          <div className="grid gap-1.5">
            <p className="text-[0.91rem] font-bold">Email</p>
            <div className="flex flex-wrap items-center gap-3">
              <span className="[overflow-wrap:anywhere]">{u.email}</span>
              <Badge tone={u.email_verified ? "success" : "warning"}>{u.email_verified ? "Verified" : "Not verified"}</Badge>
              {!u.email_verified && (
                <Button size="sm" variant="outline" disabled={resend.isPending || resend.isSuccess}
                  onClick={() => resend.mutate(undefined, { onError: err })}>
                  {resend.isSuccess ? "Verification email queued" : "Resend verification email"}
                </Button>
              )}
            </div>
            {resend.isSuccess && <p role="status" className="text-[0.86rem] text-steel">The email is queued. It can take a few minutes to arrive.</p>}
          </div>
        </Section>
      )}

      {u && (
        <Section id="signin-title" title="Sign-in methods">
          <ul className="overflow-hidden rounded-xl border border-line">
            <li className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
              <span className="font-bold">Email and password</span>
              <Button size="sm" variant="outline" onClick={() => setChangingPassword(true)}>
                {u.has_password ? "Change password" : "Set a password"}
              </Button>
            </li>
            {u.identities.map((i) => (
              <li key={`${i.provider}-${i.email}`} className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3 first:border-0">
                <span><b>{PROVIDER_LABEL[i.provider] ?? i.provider}</b>{i.email && <span className="text-steel"> · {i.email}</span>}</span>
                <span className="text-[0.86rem] text-steel">Linked {fmtDate(i.created_at)}</span>
              </li>
            ))}
          </ul>
          <PasswordDialog hasPassword={u.has_password} open={changingPassword} onOpenChange={setChangingPassword} />
        </Section>
      )}

      {u && (
        <Section id="account-data-title" title="Your account"
          description="Download everything we store about you, or delete your account and personal data.">
          <AccountDataActions me={u} />
        </Section>
      )}

      {role !== "owner" && (
        <Section id="leave-title" title="Leave workspace" description="You lose access to its watchlist and feed. An owner or admin can invite you again.">
          <Button variant="danger" className="justify-self-start" onClick={() => setLeaving(true)}>Leave {orgName}</Button>
          <Dialog open={leaving} onOpenChange={setLeaving}>
            <DialogContent title={`Leave ${orgName}?`} description="Your seat is freed. Your account isn't deleted.">
              <div className="flex justify-end gap-3">
                <DialogClose asChild><Button variant="outline">Cancel</Button></DialogClose>
                <Button variant="destructive" disabled={leave.isPending || !u}
                  onClick={() => u && leave.mutate(u.id, { onSuccess: () => window.location.assign("/app"), onError: err })}>Leave</Button>
              </div>
            </DialogContent>
          </Dialog>
        </Section>
      )}
      {role === "owner" && !readOnly && u && (
        <Section id="transfer-title" title="Transfer ownership"
          description="Owners can't leave a workspace. Hand it to another member to step down; you stay on as an admin.">
          <TransferOwnershipAction orgId={orgId} myId={u.id} />
        </Section>
      )}
      {role === "owner" && !readOnly && (
        <Section id="delete-ws-title" title="Delete workspace" description="Stops every check and removes access for all members.">
          <DeleteWorkspaceAction orgId={orgId} orgName={orgName} />
        </Section>
      )}
    </>
  );
}
