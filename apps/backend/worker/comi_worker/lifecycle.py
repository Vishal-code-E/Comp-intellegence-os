"""Subscription lifecycle: cycle rollover and plan changes (Section 06
"Billing lifecycle").

* Downgrades (and any change that is not a paid upgrade) are scheduled for
  the end of the current cycle. Upgrades take effect only after verified
  payment: the billing integration calls ``apply_now``.
* When the new plan's limits are exceeded, the user's selection of watches
  and members to keep is used; otherwise ``DOWNGRADE_RULE`` (disclosed in
  the API and README) decides. Excess watches are paused, excess members
  suspended (never removed), excess invitations revoked. Suspended members
  keep read access until ``Subscription.grace_until``.
* ``roll_over_due`` advances due subscriptions to their next cycle and
  applies scheduled changes at the boundary. It is idempotent: a change is
  applied once (status ``applied``) and periods only move forward.
* A trial without a subscription does not start another cycle: its end is
  recorded once and owners are emailed. ``billing.billing_state`` pauses new
  checks from that moment; reads and data are kept.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from comi_core.models import (
    AuditLog, Invitation, Membership, Organization, Outbox, Plan, PlanChange, Subscription, Watch,
)
from comi_core.settings import get_settings
from comi_worker import mail, plans
from comi_worker.projection import PROJECTED_STATES, checks_in

ROLE_RANK = {"owner": 0, "admin": 1, "analyst": 2, "viewer": 3}

DOWNGRADE_RULE = [
    "Owners are always kept.",
    "Other members are kept by role (admin, then analyst, then viewer), then by join date, earliest "
    "first, until the seat limit; the rest are suspended, not removed, and keep read access during "
    "the grace period.",
    "Pending invitations keep their seat oldest first while seats remain; the rest are revoked.",
    "Watches faster than the new plan's minimum interval are slowed to that minimum.",
    "Watches are kept oldest first (watches of blocked sources last) up to the active page limit; "
    "the rest are paused.",
    "If the kept watches still project more checks per cycle than the allowance, the most recently "
    "created kept watch is paused until they fit.",
]


class PlanChangeError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


@dataclass
class DowngradeOutcome:
    limits: dict[str, int | None]
    selection_used: bool
    keep_watch_ids: list[uuid.UUID] = field(default_factory=list)
    pause_watch_ids: list[uuid.UUID] = field(default_factory=list)
    slow_watches: dict[uuid.UUID, tuple[int, int]] = field(default_factory=dict)
    keep_member_ids: list[uuid.UUID] = field(default_factory=list)
    suspend_member_ids: list[uuid.UUID] = field(default_factory=list)
    revoke_invite_ids: list[uuid.UUID] = field(default_factory=list)
    projected_checks: int = 0

    @property
    def restricts(self) -> bool:
        return bool(self.pause_watch_ids or self.suspend_member_ids or self.revoke_invite_ids)

    def as_dict(self) -> dict[str, Any]:
        return {
            "limits": self.limits, "selection_used": self.selection_used,
            "keep_watch_ids": [str(i) for i in self.keep_watch_ids],
            "pause_watch_ids": [str(i) for i in self.pause_watch_ids],
            "slow_watches": [{"watch_id": str(k), "from_seconds": a, "to_seconds": b}
                             for k, (a, b) in self.slow_watches.items()],
            "keep_member_ids": [str(i) for i in self.keep_member_ids],
            "suspend_member_ids": [str(i) for i in self.suspend_member_ids],
            "revoke_invite_ids": [str(i) for i in self.revoke_invite_ids],
            "projected_checks": self.projected_checks,
        }


def _uuids(values: list[str] | list[uuid.UUID] | None) -> list[uuid.UUID] | None:
    if values is None:
        return None
    try:
        return [v if isinstance(v, uuid.UUID) else uuid.UUID(str(v)) for v in values]
    except ValueError as exc:
        raise PlanChangeError(422, "invalid_selection", "selection contains an invalid ID") from exc


def compute_downgrade(
    session: Session, org_id: uuid.UUID, plan: Plan, at: datetime, *,
    keep_watch_ids: list[uuid.UUID] | None = None, keep_member_ids: list[uuid.UUID] | None = None,
    strict: bool = True,
) -> DowngradeOutcome:
    """Decide what stays active on ``plan`` from ``at``. ``strict`` rejects a
    selection that does not fit (scheduling); when applying later, the
    selection is trimmed by the rule instead (things may have changed)."""
    limits = plans.limits_for_plan(session, org_id, plan, at)
    first = plans.Cycle(at, plans.add_months(at, 1), at.strftime("%Y-%m-%d"))
    cycles = (first, plans.next_cycle(first))
    floor = limits[plans.MIN_INTERVAL] or 0
    pages = limits[plans.ACTIVE_PAGES] or 0
    allowance = limits[plans.CHECKS] or 0
    seats = limits[plans.SEATS] or 0
    out = DowngradeOutcome(limits=limits, selection_used=keep_watch_ids is not None or keep_member_ids is not None)

    watches = session.execute(
        select(Watch).where(Watch.org_id == org_id, Watch.status.not_in(plans.INACTIVE_WATCH_STATES))
    ).scalars().all()
    watches = sorted(watches, key=lambda w: (w.status == "blocked", w.created_at, str(w.id)))
    interval = {w.id: max(w.interval_seconds, floor) for w in watches}

    def projected(kept: list[Watch]) -> int:
        return max(sum(checks_in(interval[w.id], c.seconds) for w in kept if w.status in PROJECTED_STATES)
                   for c in cycles)

    if keep_watch_ids is not None:
        wanted = set(keep_watch_ids)
        unknown = wanted - {w.id for w in watches}
        if strict and unknown:
            raise PlanChangeError(422, "invalid_selection", "keep_watch_ids must be current, unpaused watches",
                                  {"unknown_watch_ids": sorted(str(u) for u in unknown)})
        kept = [w for w in watches if w.id in wanted]
        if strict and len(kept) > pages:
            raise PlanChangeError(409, "selection_exceeds_limit", "too many watches selected for the new plan",
                                  {"metric": plans.ACTIVE_PAGES, "limit": pages, "current": len(watches),
                                   "requested": len(kept)})
        if strict and projected(kept) > allowance:
            raise PlanChangeError(409, "selection_exceeds_limit",
                                  "the selected watches project more checks than the new plan allows",
                                  {"metric": plans.CHECKS, "limit": allowance, "current": projected(watches),
                                   "requested": projected(kept), "shortfall": projected(kept) - allowance})
        kept = kept[:pages]
    else:
        kept = list(watches[:pages])
    while kept and projected(kept) > allowance:
        kept.pop()
    out.keep_watch_ids = [w.id for w in kept]
    out.pause_watch_ids = [w.id for w in watches if w not in kept]
    out.slow_watches = {w.id: (w.interval_seconds, interval[w.id]) for w in kept
                        if interval[w.id] != w.interval_seconds}
    out.projected_checks = projected(kept)

    members = session.execute(
        select(Membership).where(Membership.org_id == org_id, Membership.status == "active")
    ).scalars().all()
    owners = [m for m in members if m.role == "owner"]
    others = sorted((m for m in members if m.role != "owner"),
                    key=lambda m: (ROLE_RANK.get(m.role, 9), m.created_at, str(m.user_id)))
    available = max(0, seats - len(owners))
    if keep_member_ids is not None:
        wanted = set(keep_member_ids) - {m.user_id for m in owners}
        unknown = wanted - {m.user_id for m in others}
        if strict and unknown:
            raise PlanChangeError(422, "invalid_selection", "keep_member_ids must be active members",
                                  {"unknown_member_ids": sorted(str(u) for u in unknown)})
        selected = [m for m in others if m.user_id in wanted]
        if strict and len(selected) > available:
            raise PlanChangeError(409, "selection_exceeds_limit", "too many members selected for the new plan",
                                  {"metric": plans.SEATS, "limit": seats, "current": len(members),
                                   "requested": len(owners) + len(selected)})
        keep_m = selected[:available]
    else:
        keep_m = others[:available]
    out.keep_member_ids = [m.user_id for m in owners + keep_m]
    out.suspend_member_ids = [m.user_id for m in others if m not in keep_m]

    invites = session.execute(
        select(Invitation).where(Invitation.org_id == org_id, Invitation.status == "pending",
                                 Invitation.expires_at > at)
        .order_by(Invitation.created_at, Invitation.id)
    ).scalars().all()
    room = max(0, available - len(keep_m))
    out.revoke_invite_ids = [i.id for i in invites[room:]]
    return out


def _current(session: Session, org_id: uuid.UUID, now: datetime) -> tuple[Subscription, Plan]:
    found = plans.current_subscription(session, org_id, now) or plans.latest_subscription(session, org_id)
    if found is None:
        raise PlanChangeError(409, "no_subscription", "the organization has no subscription")
    return found


def is_upgrade(current: Plan, target: Plan) -> bool:
    return target.price_minor > current.price_minor


def scheduled_change(session: Session, org_id: uuid.UUID, lock: bool = False) -> PlanChange | None:
    stmt = select(PlanChange).where(PlanChange.org_id == org_id, PlanChange.status == "scheduled")
    return session.execute(stmt.with_for_update() if lock else stmt).scalar_one_or_none()


def schedule_change(
    session: Session, org_id: uuid.UUID, target: Plan, now: datetime, *, requested_by: uuid.UUID | None = None,
    keep_watch_ids: list[str] | None = None, keep_member_ids: list[str] | None = None,
) -> tuple[PlanChange, DowngradeOutcome]:
    """Schedule a non-upgrade plan change for the end of the current cycle,
    replacing any earlier scheduled change."""
    session.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())
    sub, current = _current(session, org_id, now)
    if target.id == current.id:
        raise PlanChangeError(409, "already_on_plan", "the organization is already on this plan version")
    if is_upgrade(current, target):
        raise PlanChangeError(409, "upgrade_requires_payment", "upgrades take effect after verified payment")
    at = sub.current_period_end
    outcome = compute_downgrade(session, org_id, target, at, keep_watch_ids=_uuids(keep_watch_ids),
                                keep_member_ids=_uuids(keep_member_ids), strict=True)
    previous = scheduled_change(session, org_id, lock=True)
    if previous is not None:
        previous.status = "canceled"
        session.flush()
    change = PlanChange(
        org_id=org_id, subscription_id=sub.id, from_plan_id=current.id, to_plan_id=target.id,
        requested_by=requested_by, effective_at=at,
        keep_watch_ids=[str(w) for w in _uuids(keep_watch_ids)] if keep_watch_ids is not None else None,
        keep_member_ids=[str(m) for m in _uuids(keep_member_ids)] if keep_member_ids is not None else None,
    )
    session.add(change)
    session.flush()
    return change, outcome


def cancel_change(session: Session, org_id: uuid.UUID) -> PlanChange:
    change = scheduled_change(session, org_id, lock=True)
    if change is None:
        raise PlanChangeError(404, "not_found", "no plan change is scheduled")
    change.status = "canceled"
    return change


def apply_change(session: Session, change: PlanChange, at: datetime) -> dict[str, Any]:
    """Apply a scheduled change at the cycle boundary ``at``."""
    session.execute(select(Organization.id).where(Organization.id == change.org_id).with_for_update())
    sub = session.get(Subscription, change.subscription_id, with_for_update=True)
    target = session.get(Plan, change.to_plan_id)
    assert sub is not None and target is not None
    outcome = compute_downgrade(
        session, change.org_id, target, at, keep_watch_ids=_uuids(change.keep_watch_ids),
        keep_member_ids=_uuids(change.keep_member_ids), strict=False,
    )
    plans.switch_plan(session, sub, target, at)
    reason = f"downgrade:{change.id}"
    for watch in session.execute(select(Watch).where(Watch.id.in_(outcome.pause_watch_ids))).scalars():
        watch.status, watch.status_reason = "paused", reason
    for wid, (_old, new) in outcome.slow_watches.items():
        watch = session.get(Watch, wid)
        if watch is not None:
            watch.interval_seconds = new
    for member in session.execute(
        select(Membership).where(Membership.org_id == change.org_id,
                                 Membership.user_id.in_(outcome.suspend_member_ids))
    ).scalars():
        member.status, member.status_reason = "suspended", reason
    for invite in session.execute(select(Invitation).where(Invitation.id.in_(outcome.revoke_invite_ids))).scalars():
        invite.status, invite.updated_at = "revoked", at
    if outcome.suspend_member_ids:
        sub.grace_until = at + timedelta(days=get_settings().downgrade_grace_days)
    result = {**outcome.as_dict(), "rule": None if outcome.selection_used else DOWNGRADE_RULE,
              "grace_until": sub.grace_until.isoformat() if sub.grace_until else None}
    change.status, change.applied_at, change.result = "applied", at, result
    session.add(AuditLog(org_id=change.org_id, actor_user_id=None, action="subscription.plan_changed",
                         target=str(change.id), details={"to_plan_id": str(target.id), **result}))
    session.add(Outbox(topic="subscription.plan_changed", dedup_key=f"plan-change:{change.id}",
                       payload={"org_id": str(change.org_id), "plan_change_id": str(change.id),
                                "plan": target.code, "version": target.version, **result}))
    session.flush()
    return result


def apply_now(session: Session, org_id: uuid.UUID, target: Plan, at: datetime) -> None:
    """Immediate plan change, for the billing integration after a verified
    upgrade payment. Cancels any scheduled downgrade."""
    session.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())
    sub, _current_plan = _current(session, org_id, at)
    previous = scheduled_change(session, org_id, lock=True)
    if previous is not None:
        previous.status = "canceled"
    plans.switch_plan(session, sub, target, at)
    session.add(AuditLog(org_id=org_id, action="subscription.upgraded", target=str(sub.id),
                         details={"plan": target.code, "version": target.version}))


def _unpaid_trial():
    return (Subscription.status == "trialing") & Subscription.provider_subscription_id.is_(None)


def _apply_due_change(session: Session, sub: Subscription, boundary: datetime) -> None:
    change = session.execute(
        select(PlanChange).where(PlanChange.subscription_id == sub.id, PlanChange.status == "scheduled",
                                 PlanChange.effective_at <= boundary).with_for_update()
    ).scalar_one_or_none()
    if change is not None:
        apply_change(session, change, boundary)


def end_trials(session: Session, now: datetime) -> int:
    """Record trials that ended without a subscription, once per end date (an
    operator may extend a trial by moving its period end)."""
    if not get_settings().trial_expiry_enabled:
        return 0
    subs = session.execute(
        select(Subscription).where(
            _unpaid_trial(), Subscription.current_period_end <= now,
            Subscription.trial_ended_at.is_(None) | (Subscription.trial_ended_at < Subscription.current_period_end),
        ).with_for_update(skip_locked=True)
    ).scalars().all()
    for sub in subs:
        _apply_due_change(session, sub, sub.current_period_end)
        sub.trial_ended_at = now
        session.add(AuditLog(org_id=sub.org_id, action="subscription.trial_ended", target=str(sub.id),
                             details={"ended_at": sub.current_period_end.isoformat()}))
        mail.trial_notice(session, sub, ended=True)
    session.flush()
    return len(subs)


def remind_trials(session: Session, now: datetime) -> int:
    """Email owners once when their trial is about to end."""
    settings = get_settings()
    if not settings.trial_expiry_enabled or settings.trial_reminder_days <= 0:
        return 0
    subs = session.execute(
        select(Subscription).where(
            _unpaid_trial(), Subscription.current_period_end > now,
            Subscription.current_period_end <= now + timedelta(days=settings.trial_reminder_days))
    ).scalars().all()
    return sum(mail.trial_notice(session, sub, ended=False) for sub in subs)


def roll_over_due(session: Session, now: datetime) -> int:
    """Advance every due subscription to the cycle containing ``now``,
    applying scheduled changes at their boundary, and end due trials.
    Returns cycles advanced plus trials ended."""
    advanced = end_trials(session, now)
    due = select(Subscription).where(
        Subscription.current_period_end <= now, Subscription.status.in_(("trialing", "active")))
    if get_settings().trial_expiry_enabled:
        due = due.where(~_unpaid_trial())
    subs = session.execute(due.with_for_update(skip_locked=True)).scalars().all()
    for sub in subs:
        while sub.current_period_end <= now:
            boundary = sub.current_period_end
            _apply_due_change(session, sub, boundary)
            sub.current_period_start = boundary
            sub.current_period_end = plans.add_months(boundary, 1)
            advanced += 1
        session.flush()
    return advanced
