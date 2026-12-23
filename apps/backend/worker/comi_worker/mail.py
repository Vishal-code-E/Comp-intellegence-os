"""Complete emails, queued in the outbox for whichever sender is configured.

Nothing here knows a provider. An email is only queued when a sender exists:
these are dated notices, and a backlog of old briefs and trial reminders must
not go out on the day a provider is connected."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from html import escape

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_core.models import Membership, Organization, Outbox, Subscription, User
from comi_core.settings import get_settings
from comi_worker.outbox import get_sender

BRAND = "compeior"


@dataclass(frozen=True)
class Email:
    subject: str
    text: str
    html: str


def app_url(path: str) -> str:
    return get_settings().app_base_url.rstrip("/") + path


def layout(body: str, footer: str) -> str:
    """Wrap escaped body HTML. Inline styles only: mail clients drop the rest."""
    return (
        '<!doctype html><html><body style="margin:0;padding:24px 12px;background:#f4f6fa;'
        'font-family:Arial,Helvetica,sans-serif;color:#17213a;line-height:1.5">'
        '<div style="max-width:600px;margin:0 auto;background:#fff;border:1px solid #dfe5ef;border-radius:12px;'
        f'padding:28px"><p style="margin:0 0 20px;font-weight:bold;color:#2551c2">{BRAND}</p>{body}</div>'
        f'<p style="max-width:600px;margin:16px auto 0;font-size:12px;color:#5c6880">{footer}</p></body></html>'
    )


def link(url: str, label: str) -> str:
    return f'<a href="{escape(url, quote=True)}" style="color:#2551c2">{escape(label)}</a>'


def queue(session: Session, topic: str, key: str, to: str, email: Email) -> bool:
    """Queue one email. ``key`` makes it at most once; False if it was
    queued before or there is no sender."""
    if get_sender(get_settings()) is None:
        return False
    return session.execute(
        insert(Outbox).values(
            id=uuid.uuid4(), topic=topic, dedup_key=key,
            payload={"to": to, "subject": email.subject, "text": email.text, "html": email.html},
        ).on_conflict_do_nothing(index_elements=["dedup_key"]).returning(Outbox.id)
    ).scalar_one_or_none() is not None


def recipients(session: Session, org_id: uuid.UUID, *where) -> list[tuple[Membership, User]]:
    """Active members with a verified address."""
    rows = session.execute(
        select(Membership, User).join(User, User.id == Membership.user_id)
        .where(Membership.org_id == org_id, Membership.status == "active", User.status == "active",
               User.email_verified_at.is_not(None), *where)
        .order_by(User.email)
    ).all()
    return [(m, u) for m, u in rows]


def trial_notice(session: Session, sub: Subscription, *, ended: bool) -> int:
    """Tell the owners that the trial is ending or has ended."""
    org = session.get(Organization, sub.org_id)
    if org is None or org.status != "active":
        return 0
    day = f"{sub.current_period_end:%B} {sub.current_period_end.day}"
    url = app_url(f"/orgs/{org.id}/billing")
    if ended:
        subject = f"The {org.name} trial has ended"
        lines = [f"The free trial for {org.name} ended on {day}, so new checks are paused.",
                 "Your watchlist, change history and team are kept. Subscribe to start checks again."]
    else:
        subject = f"The {org.name} trial ends on {day}"
        lines = [f"The free trial for {org.name} ends on {day}. After that, new checks pause.",
                 "Your watchlist, change history and team are kept either way. Subscribe before then to keep "
                 "checks running."]
    footer = f"You get this because you own the {org.name} workspace."
    email = Email(
        subject=subject, text="\n\n".join([*lines, f"Billing: {url}", footer]) + "\n",
        html=layout("".join(f"<p>{escape(line)}</p>" for line in lines) + f"<p>{link(url, 'Open billing')}</p>",
                    escape(footer)),
    )
    topic = "trial.ended" if ended else "trial.ending"
    return sum(
        queue(session, topic, f"{topic}:{sub.id}:{sub.current_period_end:%Y%m%d}:{user.id}", user.email, email)
        for _m, user in recipients(session, org.id, Membership.role == "owner")
    )


def notice(org_name: str, title: str, body: str | None, path: str) -> Email:
    """A usage or billing notice for a workspace's owners and admins."""
    return Email(**_simple(f"{org_name}: {title}", [f"{title}.", *([body] if body else [])], app_url(path),
                           f"Open {BRAND}", f"You get this because you manage the {org_name} workspace."))


# ------------------------------------------------ account emails
# These carry a link the person is waiting for, so they are queued whether or
# not a sender exists yet (unlike dated notices above). Each returns the
# payload fields to merge into its outbox row.


def _simple(subject: str, lines: list[str], url: str, label: str, footer: str) -> dict[str, str]:
    text = "\n\n".join([*lines, f"{label}: {url}", footer])
    body = "".join(f'<p style="margin:0 0 14px">{escape(line)}</p>' for line in lines)
    body += f'<p style="margin:20px 0">{link(url, label)}</p>'
    return {"subject": subject, "text": text, "html": layout(body, escape(footer))}


def verify_email(to: str, token: str, ttl_hours: int) -> dict[str, str]:
    return {"to": to, **_simple(
        f"Confirm your {BRAND} email address",
        [f"Confirm that {to} is your address to finish setting up {BRAND}.",
         f"The link works for {ttl_hours} hours."],
        app_url(f"/verify-email?token={token}"), "Confirm email address",
        "If you did not create an account, ignore this email.")}


def invite(to: str, org_name: str, role: str, token: str) -> dict[str, str]:
    return {"to": to, **_simple(
        f"You're invited to {org_name} on {BRAND}",
        [f"You have been invited to join {org_name} on {BRAND} as {role}.",
         f"{BRAND} tracks competitors' pricing and product pages and tells the team what changed."],
        app_url(f"/invites/accept?token={token}"), "Accept the invitation",
        "If you were not expecting this, ignore this email.")}


def password_reset(to: str, token: str, ttl_minutes: int) -> dict[str, str]:
    return {"to": to, **_simple(
        f"Reset your {BRAND} password",
        ["Someone asked to reset the password for this account.",
         f"The link works once, for {ttl_minutes} minutes."],
        app_url(f"/reset-password?token={token}"), "Choose a new password",
        "If you did not ask for this, ignore this email: your password stays the same.")}


def password_changed(to: str) -> dict[str, str]:
    return {"to": to, **_simple(
        f"Your {BRAND} password was changed",
        ["The password for this account was just changed, and other sign-ins were ended.",
         "If this was not you, reset your password now and contact support."],
        app_url("/forgot-password"), "Reset password", "You get this for the security of your account.")}


def account_deleted(to: str) -> dict[str, str]:
    return {"to": to, **_simple(
        f"Your {BRAND} account was deleted",
        ["Your account and its personal data were deleted, as you asked.",
         "Workspaces you shared with others stay with their other owners."],
        app_url("/"), BRAND, "This is the last email you will get from us for this account.")}


def test_message() -> dict[str, str]:
    """For scripts/send_test_email.py."""
    return _simple(f"{BRAND} test email", ["Email delivery works."], app_url("/"), f"Open {BRAND}",
                   "Sent by scripts/send_test_email.py.")
