"""Weekly brief emails: every Monday, the confirmed changes of the previous
Monday to Sunday (UTC), one email per member who wants it.

Every line comes from a confirmed change delivered to the workspace, as on the
web app's brief page. The task runs hourly and each email has a key per member
and week, so retries and restarts never send it twice."""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from html import escape
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from comi_core.models import ChangeEvent, Competitor, Delivery, Membership, Organization, Outbox, Watch
from comi_core.settings import Settings
from comi_worker import billing, mail, plans
from comi_worker.outbox import get_sender

log = logging.getLogger(__name__)

TOPIC = "brief.weekly"
# A run later than this after the send time skips the week.
SEND_WINDOW = timedelta(hours=24)
MAX_PER_COMPETITOR = 6

LABELS = {
    "price_increase": ("price increase", "price increases"), "price_decrease": ("price decrease", "price decreases"),
    "plan_added": ("plan added", "plans added"), "plan_removed": ("plan removed", "plans removed"),
    "packaging_change": ("packaging change", "packaging changes"),
    "feature_change": ("feature change", "feature changes"), "trial_change": ("trial change", "trial changes"),
    "release": ("release", "releases"),
}
SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "JPY": "¥"}


@dataclass(frozen=True)
class Item:
    delivery_id: uuid.UUID
    competitor_id: uuid.UUID
    competitor: str
    event_type: str
    title: str
    confirmed_at: datetime


# ------------------------------------------------------------------ dates


def send_time(now: datetime, hour: int) -> datetime:
    """The latest Monday ``hour``:00 UTC at or before ``now``."""
    now = now.astimezone(timezone.utc)
    monday = datetime.combine(now.date() - timedelta(days=now.weekday()), time(hour), tzinfo=timezone.utc)
    return monday if monday <= now else monday - timedelta(days=7)


def next_send(now: datetime, hour: int) -> datetime:
    return send_time(now, hour) + timedelta(days=7)


# --------------------------------------------------------------- wording


def _money(value: dict[str, Any] | None) -> str | None:
    amount = (value or {}).get("amount_minor")
    if amount is None:
        return None
    currency = (value or {}).get("currency") or "USD"
    number = f"{amount:,}" if currency in ("JPY", "KRW") else f"{amount / 100:,.2f}".removesuffix(".00")
    return f"{SYMBOLS[currency]}{number}" if currency in SYMBOLS else f"{number} {currency}"


def event_title(event_type: str, field_key: str, old: dict | None, new: dict | None) -> str:
    """One line for a change; the same wording as the app's change feed."""
    kind = (new or old or {}).get("kind")
    item = (new or old or {}).get("title")
    if kind == "release":
        return f"Released: {item}"
    if kind == "page":
        return "Product page reworked"
    if kind == "section":
        return f"{'Added' if old is None else 'Removed' if new is None else 'Updated'}: {item}"
    plan = field_key.split("|")[0].replace("-", " ").strip()
    plan = plan[:1].upper() + plan[1:] or "Plan"
    before, after = _money(old), _money(new)
    prices = f" ({before} to {after})" if before and after else ""
    if event_type in ("price_increase", "price_decrease"):
        verb = "increased" if event_type == "price_increase" else "decreased"
        base = (old or {}).get("amount_minor")
        pct = f" by {abs(round((new['amount_minor'] - base) / base * 100))}%" if prices and base and new else ""
        return f"{plan} plan {verb}{pct}{prices}"
    if event_type == "plan_added":
        return f"{plan} plan added{f' at {after}' if after else ''}"
    if event_type == "plan_removed":
        return f"{plan} plan removed"
    if event_type == "trial_change":
        a, b = (old or {}).get("trial_days"), (new or {}).get("trial_days")
        return f"{plan} trial changed from {a} to {b} days" if a and b else f"{plan} trial changed"
    return f"{plan}: {LABELS.get(event_type, (event_type,))[0]}{prices}"


def _count(n: int, event_type: str) -> str:
    return f"{n} {LABELS[event_type][n != 1]}"


def compose(org: Organization, items: list[Item], previous_total: int, pages: int, since: datetime,
            until: datetime) -> mail.Email:
    last = until - timedelta(days=1)
    period = f"{since:%b} {since.day} to {last:%b} {last.day}"
    base = f"/orgs/{org.id}"
    groups: dict[uuid.UUID, list[Item]] = {}
    for item in items:
        groups.setdefault(item.competitor_id, []).append(item)
    ordered = sorted(groups.values(), key=lambda g: (-len(g), g[0].competitor))
    pages_text = f"{pages} page{'' if pages == 1 else 's'}"
    if items:
        top = " and ".join(_count(n, t) for t, n in Counter(i.event_type for i in items).most_common(2))
        subject = f"{len(items)} competitor change{'' if len(items) == 1 else 's'} this week: {org.name}"
        headline = (f"{len(items)} confirmed change{'' if len(items) == 1 else 's'} across {len(ordered)} "
                    f"competitor{'' if len(ordered) == 1 else 's'}, {period}, including {top}. "
                    f"The week before had {previous_total}.")
    else:
        subject = f"No competitor changes this week: {org.name}"
        headline = f"No confirmed changes from {period} on the {pages_text} you monitor."

    text = [headline]
    html = [f'<p style="font-size:18px;margin:0 0 20px">{escape(headline)}</p>']
    for group in ordered:
        text.append(f"\n{group[0].competitor}")
        html.append(f'<h2 style="font-size:16px;margin:20px 0 6px">{escape(group[0].competitor)}</h2>'
                    '<ul style="margin:0;padding-left:20px">')
        for item in group[:MAX_PER_COMPETITOR]:
            url = mail.app_url(f"{base}/feed/{item.delivery_id}")
            text.append(f"- {item.title}\n  {url}")
            html.append(f'<li style="margin:4px 0">{mail.link(url, item.title)}</li>')
        more = len(group) - MAX_PER_COMPETITOR
        if more > 0:
            text.append(f"- and {more} more")
            html.append(f'<li style="margin:4px 0">and {more} more</li>')
        html.append("</ul>")
    brief_url, settings_url = mail.app_url(f"{base}/brief"), mail.app_url(f"{base}/settings")
    why = f"You get this every Monday because you are a member of {org.name}."
    text += [f"\nOpen the brief: {brief_url}", f"\n{why} Turn it off in Settings: {settings_url}"]
    html.append(f'<p style="margin:24px 0 0">{mail.link(brief_url, "Open the brief")}</p>')
    return mail.Email(subject=subject, text="\n".join(text) + "\n",
                      html=mail.layout("".join(html), f"{escape(why)} {mail.link(settings_url, 'Turn it off')}"))


# --------------------------------------------------------------- queueing


def _delivered(org_id: uuid.UUID, since: datetime, until: datetime):
    return (
        select(Delivery.id, Competitor.id, Competitor.name, ChangeEvent)
        .join(ChangeEvent, ChangeEvent.id == Delivery.event_id)
        .join(Watch, Watch.id == Delivery.watch_id)
        .join(Competitor, Competitor.id == Watch.competitor_id)
        .where(Delivery.org_id == org_id, ChangeEvent.confirmation_state == "confirmed",
               ChangeEvent.confirmed_at >= since, ChangeEvent.confirmed_at < until)
    )


def _queue_org(session: Session, org: Organization, now: datetime, until: datetime) -> int:
    since = until - timedelta(days=7)
    keys = {f"{TOPIC}:{org.id}:{user.id}:{until:%Y%m%d}": user.email
            for _m, user in mail.recipients(session, org.id, Membership.weekly_brief.is_(True))}
    keys = {k: v for k, v in keys.items() if k not in set(
        session.scalars(select(Outbox.dedup_key).where(Outbox.dedup_key.in_(keys))))}
    if not keys or not billing.org_billing_state(session, org.id, now).checks_allowed:
        return 0
    found = plans.current_subscription(session, org.id, now) or plans.latest_subscription(session, org.id)
    if found is None or not found[1].weekly_digest:
        return 0
    rows = session.execute(_delivered(org.id, since, until)
                           .order_by(ChangeEvent.confirmed_at.desc(), Delivery.id)).all()
    pages = plans.active_pages(session, org.id)
    if not rows and not pages:
        return 0  # nothing is monitored
    items = [Item(d, c, name, e.event_type, event_title(e.event_type, e.field_key, e.old_value, e.new_value),
                  e.confirmed_at) for d, c, name, e in rows]
    previous = session.scalar(select(func.count()).select_from(
        _delivered(org.id, since - timedelta(days=7), since).subquery())) or 0
    email = compose(org, items, previous, pages, since, until)
    return sum(mail.queue(session, TOPIC, key, to, email) for key, to in keys.items())


def queue_weekly_briefs(session: Session, now: datetime, settings: Settings) -> int:
    """Queue this week's emails if they are due; returns how many."""
    due = send_time(now, settings.weekly_brief_hour_utc)
    if get_sender(settings) is None or now - due > SEND_WINDOW:
        return 0
    until = datetime.combine(due.date(), time.min, tzinfo=timezone.utc)
    queued = 0
    for org in session.scalars(select(Organization).where(Organization.status == "active")).all():
        try:
            with session.begin_nested():
                queued += _queue_org(session, org, now, until)
        except Exception:  # noqa: BLE001 - one workspace must not stop the others
            log.exception("weekly brief failed for organization %s", org.id)
    return queued
