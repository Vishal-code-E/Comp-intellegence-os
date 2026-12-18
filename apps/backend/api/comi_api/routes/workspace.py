"""Saved changes (personal, per organization) and the organization audit log."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_contracts.workspace import AuditEntry, AuditPage, SavedEvent, SavedIds
from comi_core.models import AuditLog, Delivery, SavedEvent as SavedRow, User
from comi_api.deps import ALL_ROLES, MANAGE_TEAM, OrgContext, get_session, require
from comi_api.errors import ApiError, not_found
from comi_api.routes.events import _base, _feed

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["workspace"])

SAVED_LIMIT = 500


# ------------------------------------------------------------ saved changes


@router.get("/saved", response_model=list[SavedEvent])
def list_saved(ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session)):
    """The caller's saved feed items, most recently saved first."""
    rows = db.execute(
        _base(ctx.org_id).add_columns(SavedRow.created_at)
        .join(SavedRow, SavedRow.delivery_id == Delivery.id)
        .where(SavedRow.org_id == ctx.org_id, SavedRow.user_id == ctx.user_id)
        .order_by(SavedRow.created_at.desc(), SavedRow.id.desc()).limit(SAVED_LIMIT)
    ).all()
    return [SavedEvent(**_feed(*r[:5]), saved_at=r[5]) for r in rows]


@router.get("/saved/ids", response_model=SavedIds)
def saved_ids(ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session)):
    ids = db.execute(
        select(SavedRow.delivery_id).where(SavedRow.org_id == ctx.org_id, SavedRow.user_id == ctx.user_id)
        .order_by(SavedRow.created_at.desc()).limit(SAVED_LIMIT)
    ).scalars().all()
    return SavedIds(ids=list(ids))


@router.put("/saved/{event_id}", status_code=204)
def save_event(event_id: uuid.UUID, ctx: OrgContext = Depends(require(*ALL_ROLES)),
               db: Session = Depends(get_session)):
    """Save a feed item (its ``id``). Saving twice is a no-op."""
    if db.execute(_base(ctx.org_id).where(Delivery.id == event_id)).first() is None:
        raise not_found("event")
    count = db.scalar(select(func.count()).select_from(SavedRow)
                      .where(SavedRow.org_id == ctx.org_id, SavedRow.user_id == ctx.user_id)) or 0
    already = db.scalar(select(SavedRow.id).where(SavedRow.org_id == ctx.org_id, SavedRow.user_id == ctx.user_id,
                                                  SavedRow.delivery_id == event_id))
    if already is None and count >= SAVED_LIMIT:
        raise ApiError(409, "saved_limit_reached", f"you can keep up to {SAVED_LIMIT} saved changes",
                       {"limit": SAVED_LIMIT})
    db.execute(insert(SavedRow).values(org_id=ctx.org_id, user_id=ctx.user_id, delivery_id=event_id)
               .on_conflict_do_nothing(constraint="uq_saved_events_org_user_delivery"))
    db.commit()
    return Response(status_code=204)


@router.delete("/saved/{event_id}", status_code=204)
def unsave_event(event_id: uuid.UUID, ctx: OrgContext = Depends(require(*ALL_ROLES)),
                 db: Session = Depends(get_session)):
    """Remove a saved item. Removing one that isn't saved is a no-op."""
    db.execute(delete(SavedRow).where(SavedRow.org_id == ctx.org_id, SavedRow.user_id == ctx.user_id,
                                      SavedRow.delivery_id == event_id))
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- audit log

# Detail keys shown to workspace admins. Anything else recorded for
# operators (request IDs, hashes) stays out of the tenant view.
AUDIT_DETAIL_KEYS = {
    "name", "email", "role", "status", "website", "url", "interval_seconds", "watches_archived",
    "plan", "to", "effective_at", "addon", "quantity", "result", "competitor_id", "method", "provider",
    "previous",
}


def _encode(at: datetime, entry_id: uuid.UUID) -> str:
    raw = json.dumps({"t": at.isoformat(), "id": str(entry_id)}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return datetime.fromisoformat(data["t"]), uuid.UUID(data["id"])
    except (ValueError, KeyError, TypeError):
        raise ApiError(422, "invalid_cursor", "cursor is malformed", [{"loc": ["query", "cursor"]}])


def _safe_details(details: dict | None) -> dict:
    out: dict = {}
    for key, value in (details or {}).items():
        if key in AUDIT_DETAIL_KEYS and (value is None or isinstance(value, (str, int, float, bool))):
            out[key] = value
    return out


@router.get("/audit", response_model=AuditPage)
def list_audit(action: str | None = Query(default=None, max_length=80,
                                          description="Prefix match, e.g. member. or watch."),
               limit: int = Query(default=50, ge=1, le=100), cursor: str | None = None,
               ctx: OrgContext = Depends(require(*MANAGE_TEAM)), db: Session = Depends(get_session)):
    """This organization's activity, newest first (Owner and Admin). Operator
    actions on shared sources carry no organization and are never included."""
    stmt = (select(AuditLog, User).outerjoin(User, User.id == AuditLog.actor_user_id)
            .where(AuditLog.org_id == ctx.org_id))
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action))
    if cursor:
        at, eid = _decode(cursor)
        stmt = stmt.where(tuple_(AuditLog.created_at, AuditLog.id) < tuple_(at, eid))
    rows = db.execute(stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1)).all()
    items = [
        AuditEntry(id=a.id, action=a.action, actor_user_id=a.actor_user_id,
                   actor_email=u.email if u else None, actor_name=u.display_name if u else None,
                   target=a.target, details=_safe_details(a.details), created_at=a.created_at)
        for a, u in rows[:limit]
    ]
    next_cursor = _encode(rows[limit - 1][0].created_at, rows[limit - 1][0].id) if len(rows) > limit else None
    return AuditPage(items=items, next_cursor=next_cursor)

