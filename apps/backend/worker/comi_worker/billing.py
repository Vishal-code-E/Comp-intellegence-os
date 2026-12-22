"""Billing domain, independent of the payment provider (spec Section 06
"Billing lifecycle", Section 09 "Billing safety").

* Provider price IDs map to plan and add-on *versions* through configuration
  (``COMI_STRIPE_PRICES``), recorded in ``provider_prices`` so that retired
  prices keep resolving. Entitlements always come from the versioned plan
  or add-on, never from the price.
* Provider state is applied as a snapshot of the whole subscription, so
  events may arrive in any order: a snapshot older than the newest one
  applied (``Subscription.provider_synced_at``) is ignored, and applying the
  same snapshot twice changes nothing.
* Invoice state is kept per invoice; ``paid`` is final, so a late
  "payment failed" for an invoice that was paid changes nothing. Payment
  grace is derived from the oldest unpaid failed invoice.
* After a failed payment, checks continue for ``COMI_PAYMENT_GRACE_DAYS``;
  then new checks pause. Reads, data and members are never removed.
* A chargeback pauses new checks while it is open and after it is lost, and
  stops further purchases on that subscription. Refunds and lost chargebacks
  come off the invoice's revenue.
* Upgrades apply immediately (the provider prorates). Downgrades use the
  Step 2 selection flow and apply at the cycle end.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.orm import Session

from comi_core.models import (
    Addon, AuditLog, BillingCheckout, BillingDispute, BillingEvent, BillingInvoice, Entitlement, Organization, Outbox, Plan,
    PlanChange, ProviderPrice, Subscription,
)
from comi_core.settings import get_settings
from comi_worker import lifecycle, plans


class BillingError(Exception):
    """A billing request or event that cannot be applied. ``status`` is the
    HTTP status an API route should answer with."""

    def __init__(self, code: str, message: str, status: int = 409, details: dict | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


# ------------------------------------------------------------- price map


@dataclass(frozen=True)
class PriceEntry:
    price_id: str
    kind: Literal["plan", "addon"]
    code: str
    version: int


def parse_price_map(raw: str) -> list[PriceEntry]:
    """``price_abc=plan:growth@1,price_def=addon:extra_seat@1``."""
    entries: list[PriceEntry] = []
    seen: set[str] = set()
    for part in (p.strip() for p in raw.split(",")):
        if not part:
            continue
        try:
            price_id, target = (x.strip() for x in part.split("=", 1))
            kind, rest = target.split(":", 1)
            code, version = rest.split("@", 1)
            entry = PriceEntry(price_id, kind, code.strip(), int(version))  # type: ignore[arg-type]
        except ValueError as exc:
            raise ValueError(f"invalid price mapping {part!r}; expected price_id=plan:code@version") from exc
        if entry.kind not in ("plan", "addon") or not entry.price_id or not entry.code or entry.version < 1:
            raise ValueError(f"invalid price mapping {part!r}")
        if entry.price_id in seen:
            raise ValueError(f"price {entry.price_id!r} is mapped twice")
        seen.add(entry.price_id)
        entries.append(entry)
    return entries


def _target(session: Session, entry: PriceEntry) -> Plan | Addon:
    model = Plan if entry.kind == "plan" else Addon
    found = session.execute(
        select(model).where(model.code == entry.code, model.version == entry.version)
    ).scalar_one_or_none()
    if found is None:
        raise ValueError(f"price {entry.price_id!r} maps to unknown {entry.kind} {entry.code}@{entry.version}")
    return found


def ensure_price_map(session: Session, provider: str, entries: list[PriceEntry]) -> None:
    """Record the configured mapping. A price ID never changes target: if it
    is already recorded for another plan or add-on, configuration is wrong."""
    for entry in entries:
        target = _target(session, entry)
        plan_id = target.id if isinstance(target, Plan) else None
        addon_id = target.id if isinstance(target, Addon) else None
        session.execute(
            insert(ProviderPrice).values(id=uuid.uuid4(), provider=provider, provider_price_id=entry.price_id,
                                         plan_id=plan_id, addon_id=addon_id)
            .on_conflict_do_nothing(constraint="uq_provider_prices_provider_price")
        )
        row = session.execute(select(ProviderPrice).where(
            ProviderPrice.provider == provider, ProviderPrice.provider_price_id == entry.price_id)).scalar_one()
        if (row.plan_id, row.addon_id) != (plan_id, addon_id):
            raise ValueError(f"price {entry.price_id!r} is already mapped to another plan or add-on")
    session.flush()


def price_for(entries: list[PriceEntry], kind: str, code: str, version: int) -> str:
    for e in entries:
        if (e.kind, e.code, e.version) == (kind, code, version):
            return e.price_id
    raise BillingError("price_not_configured", f"no provider price is configured for {kind} {code}@{version}",
                       503, {"kind": kind, "code": code, "version": version})


# ------------------------------------------------------------- snapshots


@dataclass
class Item:
    item_id: str
    price_id: str
    quantity: int


@dataclass
class SubscriptionSnapshot:
    provider: str
    subscription_id: str
    customer_id: str | None
    status: str  # provider status
    items: list[Item]
    period_start: datetime | None
    period_end: datetime | None
    cancel_at_period_end: bool = False
    canceled_at: datetime | None = None
    schedule_id: str | None = None
    org_hint: uuid.UUID | None = None  # metadata we set at checkout (signed by the provider)


@dataclass
class InvoiceSnapshot:
    provider: str
    invoice_id: str
    subscription_id: str | None
    customer_id: str | None
    status: Literal["open", "failed", "paid", "void"]
    currency: str
    amount_due_minor: int
    amount_paid_minor: int
    tax_minor: int
    billing_reason: str | None
    period_start: datetime | None
    period_end: datetime | None
    created_at: datetime
    org_hint: uuid.UUID | None = None


@dataclass
class DisputeSnapshot:
    provider: str
    dispute_id: str
    invoice_id: str
    amount_minor: int
    currency: str
    reason: str | None
    status: str  # provider status
    opened_at: datetime


# Provider status -> our subscription status. "incomplete" (first payment
# not made yet) is not applied at all.
STATUS_MAP = {
    "active": "active", "trialing": "trialing", "past_due": "past_due", "unpaid": "past_due",
    "canceled": "canceled", "incomplete_expired": "canceled", "paused": "paused",
}
ENTITLED_STATUSES = ("active", "trialing", "past_due")


@dataclass
class Resolved:
    plan: Plan
    addons: dict[uuid.UUID, tuple[Addon, int]] = field(default_factory=dict)


def resolve_items(session: Session, provider: str, items: list[Item]) -> Resolved:
    """Plan and add-on versions of a subscription's items. Exactly one item
    must be a plan; an unmapped price fails the event so it is retried
    after configuration is fixed."""
    ids = [i.price_id for i in items]
    rows = {p.provider_price_id: p for p in session.execute(
        select(ProviderPrice).where(ProviderPrice.provider == provider, ProviderPrice.provider_price_id.in_(ids))
    ).scalars()} if ids else {}
    unknown = sorted({i for i in ids if i not in rows})
    if unknown:
        raise BillingError("unknown_price", f"unmapped provider price(s): {', '.join(unknown)}", 422,
                           {"prices": unknown})
    plan_rows = [rows[i.price_id] for i in items if rows[i.price_id].plan_id is not None]
    if len(plan_rows) != 1:
        raise BillingError("plan_item_count", f"expected one plan item, found {len(plan_rows)}", 422)
    plan = session.get(Plan, plan_rows[0].plan_id)
    assert plan is not None
    out = Resolved(plan)
    for item in items:
        addon_id = rows[item.price_id].addon_id
        if addon_id is None or item.quantity <= 0:
            continue
        addon = session.get(Addon, addon_id)
        assert addon is not None
        prev = out.addons.get(addon_id, (addon, 0))[1]
        out.addons[addon_id] = (addon, prev + item.quantity)
    return out


# ---------------------------------------------------------- subscriptions


def _lock_org(session: Session, org_id: uuid.UUID) -> None:
    session.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())


def _org_subscription(session: Session, org_id: uuid.UUID, lock: bool = False) -> Subscription | None:
    """Latest subscription of an org. Lock order is organization row, then
    subscription row (as in ``lifecycle``): lock only after ``_lock_org``."""
    stmt = (select(Subscription).where(Subscription.org_id == org_id)
            .order_by(Subscription.current_period_start.desc()).limit(1))
    return session.execute(stmt.with_for_update() if lock else stmt).scalar_one_or_none()


def org_subscription(session: Session, org_id: uuid.UUID) -> Subscription | None:
    return _org_subscription(session, org_id)


def find_subscription(session: Session, provider: str, provider_sub_id: str | None,
                      org_hint: uuid.UUID | None) -> Subscription | None:
    if provider_sub_id:
        found = session.execute(select(Subscription).where(
            Subscription.provider == provider, Subscription.provider_subscription_id == provider_sub_id)
        ).scalar_one_or_none()
        if found is not None:
            return found
    if org_hint is not None and session.get(Organization, org_hint) is not None:
        return _org_subscription(session, org_hint)
    return None


def has_provider_subscription(sub: Subscription | None) -> bool:
    """A live provider subscription: changes go through it, not Checkout."""
    return sub is not None and bool(sub.provider_subscription_id) and sub.status != "canceled"


def _emit(session: Session, sub: Subscription, action: str, dedup: str, details: dict) -> None:
    session.add(AuditLog(org_id=sub.org_id, actor_user_id=None, action=action, target=str(sub.id),
                         details=details))
    session.execute(
        insert(Outbox).values(id=uuid.uuid4(), topic=action, dedup_key=dedup,
                              payload={"org_id": str(sub.org_id), **details})
        .on_conflict_do_nothing(index_elements=["dedup_key"])
    )


def snapshot_time(now: datetime) -> datetime:
    """Ordering time for a snapshot read from the provider's API (not a
    webhook). Provider event times have whole-second resolution, so this is
    rounded down: an event from the same second still applies after it."""
    return now.replace(microsecond=0)


def sync_subscription(session: Session, snap: SubscriptionSnapshot, as_of: datetime, now: datetime) -> str:
    """Apply a provider subscription snapshot taken at ``as_of``. Returns an
    outcome code; anything but ``synced`` changed nothing."""
    sub = find_subscription(session, snap.provider, snap.subscription_id, snap.org_hint)
    if sub is None:
        return "unknown_subscription"
    _lock_org(session, sub.org_id)
    session.refresh(sub, with_for_update=True)
    if sub.provider_subscription_id not in (None, snap.subscription_id):
        if sub.status != "canceled":
            # A second live subscription for one organization: never merge
            # them silently. Staff resolve it in the provider dashboard.
            _emit(session, sub, "billing.duplicate_subscription",
                  f"dup-sub:{sub.org_id}:{snap.subscription_id}",
                  {"existing": sub.provider_subscription_id, "other": snap.subscription_id})
            return "other_subscription_active"
        if snap.status not in ENTITLED_STATUSES:
            return "stale"  # an old subscription's events after a newer one replaced it
        sub.provider_synced_at = None  # a new subscription replaces the canceled one
    if sub.provider_synced_at is not None and as_of < sub.provider_synced_at:
        return "stale"
    if snap.status not in STATUS_MAP:  # incomplete: first payment not made yet
        return "not_paid"
    resolved = resolve_items(session, snap.provider, snap.items)

    old_status = sub.status
    sub.provider, sub.provider_subscription_id = snap.provider, snap.subscription_id
    sub.provider_customer_id = snap.customer_id or sub.provider_customer_id
    sub.status = STATUS_MAP[snap.status]
    sub.cancel_at_period_end, sub.canceled_at = snap.cancel_at_period_end, snap.canceled_at
    sub.provider_schedule_id = snap.schedule_id
    if snap.period_start is not None and snap.period_end is not None:
        sub.current_period_start, sub.current_period_end = snap.period_start, snap.period_end
    sub.provider_synced_at = as_of
    session.flush()

    current = session.get(Plan, sub.plan_id)
    assert current is not None
    if sub.status in ENTITLED_STATUSES and resolved.plan.id != current.id:
        _change_plan(session, sub, current, resolved.plan, now)
    if sub.status in ENTITLED_STATUSES:
        sync_addons(session, sub, resolved.addons, now)
    if sub.status == "canceled" and old_status != "canceled":
        _emit(session, sub, "billing.subscription_canceled", f"canceled:{snap.subscription_id}",
              {"subscription": snap.subscription_id})
    recompute_dunning(session, sub, as_of)
    recompute_disputed(session, sub)
    session.flush()
    return "synced"


def _change_plan(session: Session, sub: Subscription, current: Plan, target: Plan, now: datetime) -> None:
    if lifecycle.is_upgrade(current, target):
        lifecycle.apply_now(session, sub.org_id, target, now)
        return
    change = lifecycle.scheduled_change(session, sub.org_id, lock=True)
    if change is None or change.to_plan_id != target.id:
        # The provider moved to a lower plan without our scheduled change
        # (e.g. from its dashboard). It already charges the lower price, so
        # apply now with the disclosed rule rather than over-serve.
        if change is not None:
            change.status = "canceled"
            session.flush()
        change = PlanChange(org_id=sub.org_id, subscription_id=sub.id, from_plan_id=current.id,
                            to_plan_id=target.id, effective_at=now)
        session.add(change)
        session.flush()
        session.add(AuditLog(org_id=sub.org_id, action="billing.provider_initiated_downgrade",
                             target=str(change.id), details={"to": f"{target.code}@{target.version}"}))
    lifecycle.apply_change(session, change, now)


def sync_addons(session: Session, sub: Subscription, wanted: dict[uuid.UUID, tuple[Addon, int]],
                now: datetime) -> list[str]:
    """Make the org's add-on entitlements match the provider's quantities.
    Rows are end-dated and re-granted, never edited, so history is kept."""
    have: dict[uuid.UUID, list[Entitlement]] = {}
    for ent, _addon in plans.active_addons(session, sub.org_id, now):
        have.setdefault(ent.addon_id, []).append(ent)  # type: ignore[arg-type]
    changed: list[str] = []
    for addon_id in set(have) | set(wanted):
        held = sum(e.quantity or 0 for e in have.get(addon_id, []))
        addon, qty = wanted.get(addon_id, (None, 0))
        if held == qty:
            continue
        for ent in have.get(addon_id, []):
            plans.end_addon(session, ent.id, now)
        if addon is not None and qty > 0:
            session.add(Entitlement(org_id=sub.org_id, subscription_id=sub.id, metric=addon.metric,
                                    limit_value=addon.units * qty, source="addon", addon_id=addon.id,
                                    quantity=qty, effective_from=now))
        changed.append(f"{addon_id}:{held}->{qty}")
    if changed:
        session.add(AuditLog(org_id=sub.org_id, action="billing.addons_synced", target=str(sub.id),
                             details={"changes": changed}))
        session.flush()
    return changed


# --------------------------------------------------------------- invoices


def record_invoice(session: Session, inv: InvoiceSnapshot, as_of: datetime) -> str:
    sub = find_subscription(session, inv.provider, inv.subscription_id, inv.org_hint)
    if sub is None and inv.customer_id:
        sub = session.execute(select(Subscription).where(
            Subscription.provider == inv.provider, Subscription.provider_customer_id == inv.customer_id)
        ).scalars().first()
    if sub is None:
        return "unknown_invoice"
    _lock_org(session, sub.org_id)
    session.execute(
        insert(BillingInvoice).values(
            id=uuid.uuid4(), org_id=sub.org_id, provider=inv.provider, provider_invoice_id=inv.invoice_id,
            provider_subscription_id=inv.subscription_id, status="open", currency=inv.currency.upper()[:3],
            amount_due_minor=inv.amount_due_minor, amount_paid_minor=0, revenue_minor=0,
            billing_reason=inv.billing_reason, period_start=inv.period_start, period_end=inv.period_end,
            invoice_created_at=inv.created_at,
        ).on_conflict_do_nothing(constraint="uq_billing_invoices_provider_invoice")
    )
    row = session.execute(select(BillingInvoice).where(
        BillingInvoice.provider == inv.provider, BillingInvoice.provider_invoice_id == inv.invoice_id
    ).with_for_update()).scalar_one()
    if row.status == "paid":
        outcome = "already_paid"  # a late failure for a paid invoice changes nothing
    elif inv.status == "paid":
        row.status, row.paid_at = "paid", as_of
        row.amount_paid_minor, row.tax_minor = inv.amount_paid_minor, inv.tax_minor
        _set_revenue(session, row)
        outcome = "paid"
    elif inv.status == "failed":
        row.status = "failed"
        row.first_failed_at = min(row.first_failed_at or as_of, as_of)
        outcome = "failed"
    elif inv.status == "void":
        row.status = "void"
        outcome = "void"
    else:
        outcome = "open"
    row.amount_due_minor = inv.amount_due_minor
    row.updated_at = as_of
    session.flush()
    recompute_dunning(session, sub, as_of)
    return outcome


def recompute_dunning(session: Session, sub: Subscription, as_of: datetime) -> None:
    """Payment grace starts at the first failure of the oldest unpaid invoice
    (or when the provider reports past_due) and ends after the configured
    days. Paying (or voiding) every failed invoice clears it."""
    failed_at = session.execute(
        select(BillingInvoice.first_failed_at).where(
            BillingInvoice.org_id == sub.org_id, BillingInvoice.status == "failed",
            BillingInvoice.provider_subscription_id == sub.provider_subscription_id)
        .order_by(BillingInvoice.first_failed_at).limit(1)
    ).scalar_one_or_none()
    if failed_at is None and sub.status == "past_due":
        failed_at = sub.payment_failed_at or as_of
    if failed_at == sub.payment_failed_at:
        return
    before = sub.payment_failed_at
    sub.payment_failed_at = failed_at
    sub.payment_grace_until = failed_at + timedelta(days=get_settings().payment_grace_days) if failed_at else None
    if failed_at is not None and before is None:
        _emit(session, sub, "billing.payment_failed", f"payment-failed:{sub.id}:{failed_at.isoformat()}",
              {"payment_failed_at": failed_at.isoformat(), "grace_until": sub.payment_grace_until.isoformat()})
    elif failed_at is None:
        _emit(session, sub, "billing.payment_recovered", f"payment-recovered:{sub.id}:{before.isoformat()}",
              {"payment_failed_at": before.isoformat() if before else None})


# ---------------------------------------------------- refunds, chargebacks

# The bank has taken (or kept) the money. Inquiries ("warning_*") have not
# moved any money yet and only alert staff.
OPEN_DISPUTES = ("needs_response", "under_review", "appeal_needs_response", "appeal_under_review")
BLOCKING_DISPUTES = (*OPEN_DISPUTES, "lost")


def _locked_invoice(session: Session, provider: str, invoice_id: str) -> BillingInvoice:
    """A known invoice, locked after its organization. An unknown one fails
    the event: it is retried (the invoice event may be late) and then stays
    failed, which alerts staff, because money moved that we can't place."""
    match = (BillingInvoice.provider == provider, BillingInvoice.provider_invoice_id == invoice_id)
    org_id = session.execute(select(BillingInvoice.org_id).where(*match)).scalar_one_or_none()
    if org_id is None:
        raise BillingError("unknown_invoice", f"no invoice {invoice_id} is recorded", 422)
    _lock_org(session, org_id)
    return session.execute(select(BillingInvoice).where(*match).with_for_update()
                           .execution_options(populate_existing=True)).scalar_one()


def _set_revenue(session: Session, row: BillingInvoice) -> None:
    """Revenue excludes tax and whatever was refunded or lost to a chargeback
    (returned money is assumed to carry tax in proportion)."""
    lost = session.execute(select(func.coalesce(func.sum(BillingDispute.amount_minor), 0)).where(
        BillingDispute.provider == row.provider, BillingDispute.provider_invoice_id == row.provider_invoice_id,
        BillingDispute.status == "lost")).scalar_one()
    paid = row.amount_paid_minor
    kept = max(0, paid - (row.refunded_minor or 0) - int(lost))
    row.revenue_minor = max(0, paid - (row.tax_minor or 0)) * kept // paid if paid else 0


def record_refund(session: Session, provider: str, invoice_id: str, refunded_minor: int, as_of: datetime) -> str:
    """``refunded_minor`` is the total refunded so far, so late or repeated
    events change nothing."""
    row = _locked_invoice(session, provider, invoice_id)
    if refunded_minor <= row.refunded_minor:
        return "stale"
    row.refunded_minor, row.updated_at = refunded_minor, as_of
    _set_revenue(session, row)
    session.add(AuditLog(org_id=row.org_id, action="billing.refunded", target=str(row.id),
                         details={"refunded_minor": refunded_minor, "currency": row.currency}))
    session.flush()
    return "refunded"


def record_dispute(session: Session, snap: DisputeSnapshot, as_of: datetime) -> str:
    invoice = _locked_invoice(session, snap.provider, snap.invoice_id)
    row = session.execute(select(BillingDispute).where(
        BillingDispute.provider == snap.provider, BillingDispute.provider_dispute_id == snap.dispute_id)
    ).scalar_one_or_none()
    if row is not None and as_of < row.synced_at:
        return "stale"
    before = row.status if row is not None else None
    if row is None:
        row = BillingDispute(org_id=invoice.org_id, provider=snap.provider, provider_dispute_id=snap.dispute_id,
                             provider_invoice_id=snap.invoice_id,
                             provider_subscription_id=invoice.provider_subscription_id, opened_at=snap.opened_at)
        session.add(row)
    row.amount_minor, row.currency = snap.amount_minor, snap.currency.upper()[:3]
    row.reason, row.status, row.synced_at = (snap.reason or "")[:80] or None, snap.status[:40], as_of
    session.flush()
    _set_revenue(session, invoice)
    sub = _org_subscription(session, invoice.org_id, lock=True)
    if sub is not None:
        recompute_disputed(session, sub)
        if before != row.status:
            _emit(session, sub, "billing.dispute_updated", f"dispute:{snap.dispute_id}:{row.status}",
                  {"dispute": snap.dispute_id, "status": row.status, "reason": row.reason,
                   "amount_minor": row.amount_minor, "currency": row.currency})
    session.flush()
    return "disputed"


def recompute_disputed(session: Session, sub: Subscription) -> None:
    sub.disputed_at = session.execute(select(func.min(BillingDispute.opened_at)).where(
        BillingDispute.org_id == sub.org_id, BillingDispute.status.in_(BLOCKING_DISPUTES),
        BillingDispute.provider_subscription_id == sub.provider_subscription_id)).scalar_one()


def ensure_can_buy(session: Session, sub: Subscription) -> None:
    """Nothing more is sold to an organization while a chargeback is open, or
    on a subscription whose payment was charged back."""
    open_dispute = session.execute(select(BillingDispute.id).where(
        BillingDispute.org_id == sub.org_id, BillingDispute.status.in_(OPEN_DISPUTES)).limit(1)).first()
    if open_dispute is not None or (sub.disputed_at is not None and has_provider_subscription(sub)):
        raise BillingError("payment_disputed", "a payment for this workspace is disputed; contact support", 403)


# ------------------------------------------------------------- checkouts


def locked_checkout(session: Session, provider: str, session_id: str) -> BillingCheckout | None:
    """One of our checkouts, locked after its organization (the order
    ``start_checkout`` takes them in)."""
    match = (BillingCheckout.provider == provider, BillingCheckout.provider_session_id == session_id)
    org_id = session.execute(select(BillingCheckout.org_id).where(*match)).scalar_one_or_none()
    if org_id is None:
        return None
    _lock_org(session, org_id)
    return session.execute(select(BillingCheckout).where(*match).with_for_update()
                           .execution_options(populate_existing=True)).scalar_one()


def expire_checkout(session: Session, provider: str, session_id: str) -> str:
    co = locked_checkout(session, provider, session_id)
    if co is None:
        return "unknown_checkout"
    if co.status != "open":
        return "stale"
    co.status = "expired"
    session.flush()
    return "expired"


def complete_checkout(session: Session, provider: str, session_id: str, provider_sub_id: str | None,
                      customer_id: str | None, now: datetime) -> str:
    """Mark our checkout complete and link the provider IDs, so invoice
    events resolve before the subscription events arrive. Entitlements
    change only through the subscription snapshot (after payment)."""
    co = locked_checkout(session, provider, session_id)
    if co is None:
        return "unknown_checkout"
    if co.status == "completed":
        return "already_completed"
    co.status, co.completed_at = "completed", now
    sub = _org_subscription(session, co.org_id, lock=True)
    if sub is not None and provider_sub_id and not has_provider_subscription(sub):
        if sub.provider_subscription_id != provider_sub_id:
            sub.provider_synced_at = None
        sub.provider, sub.provider_subscription_id = provider, provider_sub_id
        sub.provider_customer_id = customer_id or sub.provider_customer_id
    session.add(AuditLog(org_id=co.org_id, action="billing.checkout_completed", target=str(co.id),
                         details={"subscription": provider_sub_id}))
    session.flush()
    return "completed"


# ---------------------------------------------------------- billing state


@dataclass(frozen=True)
class BillingState:
    state: Literal["ok", "grace", "paused"]
    reason: str | None = None
    grace_until: datetime | None = None

    @property
    def checks_allowed(self) -> bool:
        return self.state != "paused"


REASON_TEXT = {
    "payment_failed": "A payment failed. Checks continue until the grace period ends.",
    "payment_overdue": "Checks are paused because a payment is overdue. Your data and history are kept.",
    "payment_disputed": "Checks are paused because a payment was disputed with the bank. Contact support to resolve it.",
    "trial_ended": "Checks are paused because the free trial ended. Your data and history are kept.",
    "subscription_canceled": "Checks are paused because the subscription was canceled. Your data is kept.",
    "subscription_paused": "Checks are paused because the subscription is paused. Your data is kept.",
}


def trial_ends_at(sub: Subscription) -> datetime | None:
    """When checks stop unless someone subscribes; None if that can't happen
    (a subscription exists, or trials are set to roll over)."""
    if sub.provider_subscription_id or sub.status != "trialing" or not get_settings().trial_expiry_enabled:
        return None
    return sub.current_period_end


def billing_state(sub: Subscription | None, now: datetime) -> BillingState:
    """Whether new checks may run. Read access is never affected."""
    if sub is None:
        return BillingState("ok")
    if not sub.provider_subscription_id:  # trial or manually provisioned
        ends = trial_ends_at(sub)
        return BillingState("paused", "trial_ended") if ends is not None and ends <= now else BillingState("ok")
    if sub.status == "canceled":
        return BillingState("paused", "subscription_canceled")
    if sub.status == "paused":
        return BillingState("paused", "subscription_paused")
    if sub.disputed_at is not None:  # no grace: the bank has taken the money back
        return BillingState("paused", "payment_disputed")
    if sub.payment_failed_at is not None:
        if sub.payment_grace_until is not None and now < sub.payment_grace_until:
            return BillingState("grace", "payment_failed", sub.payment_grace_until)
        return BillingState("paused", "payment_overdue", sub.payment_grace_until)
    return BillingState("ok")


def org_billing_state(session: Session, org_id: uuid.UUID, now: datetime) -> BillingState:
    sub = session.execute(
        select(Subscription).where(Subscription.org_id == org_id)
        .order_by(Subscription.current_period_start.desc()).limit(1)
    ).scalar_one_or_none()
    return billing_state(sub, now)


def paused_orgs(session: Session, org_ids: set[uuid.UUID], now: datetime) -> dict[uuid.UUID, BillingState]:
    """Organizations (of ``org_ids``) whose new checks are paused by billing."""
    if not org_ids:
        return {}
    rows = session.execute(
        select(Subscription).ext(distinct_on(Subscription.org_id)).where(Subscription.org_id.in_(org_ids))
        .order_by(Subscription.org_id, Subscription.current_period_start.desc())
    ).scalars().all()
    out = {}
    for sub in rows:
        st = billing_state(sub, now)
        if not st.checks_allowed:
            out[sub.org_id] = st
    return out


# ---------------------------------------------------------------- events


def store_event(session: Session, provider: str, event_id: str, event_type: str, payload: dict,
                created_at: datetime | None) -> BillingEvent:
    """Store a verified event (once) and return it locked for processing."""
    session.execute(
        insert(BillingEvent).values(
            id=uuid.uuid4(), provider=provider, provider_event_id=event_id, event_type=event_type[:80],
            payload=payload, event_created_at=created_at, status="received",
        ).on_conflict_do_nothing(constraint="uq_billing_events_provider_event")
    )
    session.commit()
    return session.execute(select(BillingEvent).where(
        BillingEvent.provider == provider, BillingEvent.provider_event_id == event_id
    ).with_for_update()).scalar_one()
