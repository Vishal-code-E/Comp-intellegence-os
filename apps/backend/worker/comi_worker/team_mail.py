"""Messages for the people who run compeior: contact form, unusual cost,
chargebacks and duplicate subscriptions. Rendered when they are sent, so
messages stored before email was connected are still delivered."""

from __future__ import annotations

import uuid
from html import escape

from sqlalchemy.orm import Session

from comi_core.models import Organization
from comi_worker import mail
from comi_worker.briefs import money

TOPICS = ("support.contact", "admin.cost_alert", "billing.dispute_updated", "billing.duplicate_subscription")

FOOTER = "Sent to the compeior team address (COMI_TEAM_EMAIL)."


def _org(session: Session, p: dict) -> str:
    org = session.get(Organization, uuid.UUID(p["org_id"])) if p.get("org_id") else None
    return f"{org.name} ({org.id})" if org else str(p.get("org_id"))


def _content(session: Session, topic: str, p: dict) -> tuple[str, list[str]]:
    if topic == "support.contact":
        return f"Contact form: {p['topic']}, from {p['name'] or p['email']}", [
            f"From: {p['name']} <{p['email']}>", f"Reference: {p['reference']}", p["message"]]
    org = _org(session, p)
    if topic == "admin.cost_alert":
        return f"Cost alert: {org}", [
            f"{org} on the {p['plan']} plan cost ${p['cycle_cost_usd']} this cycle (from {p['cycle']}).",
            f"That is {p['share'] * 100:.0f}% of its price; the alert level is {p['threshold_pct']}%."]
    if topic == "billing.dispute_updated":
        return f"Chargeback {p['status']}: {org}", [
            f"{org}: {money(p)}, status {p['status']}, "
            f"reason {p.get('reason') or 'not given'}.",
            f"Answer it in the Stripe dashboard before the deadline ({p['dispute']})."]
    return f"Second subscription ignored: {org}", [
        f"{org} already has {p['existing']}, and {p['other']} was started as well.",
        "The second one was not applied, but the customer may be paying for both. Resolve it in the Stripe dashboard."]


def render(session: Session, topic: str, p: dict) -> dict[str, str]:
    subject, lines = _content(session, topic, p)
    body = "".join(f'<p style="margin:0 0 14px;white-space:pre-wrap">{escape(line)}</p>' for line in lines)
    out = {"subject": subject[:200], "text": "\n\n".join([*lines, FOOTER]) + "\n", "html": mail.layout(body, escape(FOOTER))}
    if topic == "support.contact":
        out["reply_to"] = p["email"]  # answering the email answers the person
    return out
