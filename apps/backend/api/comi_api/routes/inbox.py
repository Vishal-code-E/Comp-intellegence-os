"""In-app notifications: the caller's own, per workspace (the bell)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from comi_contracts.account import NotificationList, NotificationOut, NotificationsRead
from comi_core.models import Notification, utcnow
from comi_api.deps import ALL_ROLES, OrgContext, get_session, require

router = APIRouter(prefix="/v1/orgs/{org_id}/inbox", tags=["inbox"])


def _mine(ctx: OrgContext):
    return (Notification.org_id == ctx.org_id, Notification.user_id == ctx.user_id)


@router.get("", response_model=NotificationList)
def list_inbox(org_id: uuid.UUID, unread_only: bool = False, limit: int = Query(30, ge=1, le=100),
               ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session)):
    where = list(_mine(ctx))
    if unread_only:
        where.append(Notification.read_at.is_(None))
    rows = db.execute(select(Notification).where(*where)
                      .order_by(Notification.created_at.desc(), Notification.id).limit(limit)).scalars().all()
    unread = db.execute(select(func.count()).select_from(Notification)
                        .where(*_mine(ctx), Notification.read_at.is_(None))).scalar_one()
    return NotificationList(unread=unread, items=[
        NotificationOut(id=n.id, kind=n.kind, title=n.title, body=n.body, link=n.link, created_at=n.created_at,
                        read=n.read_at is not None) for n in rows])


@router.post("/read", status_code=204)
def mark_read(org_id: uuid.UUID, body: NotificationsRead, ctx: OrgContext = Depends(require(*ALL_ROLES)),
              db: Session = Depends(get_session)):
    stmt = update(Notification).where(*_mine(ctx), Notification.read_at.is_(None))
    if body.ids is not None:
        stmt = stmt.where(Notification.id.in_(body.ids))
    db.execute(stmt.values(read_at=utcnow()))
    db.commit()
    return Response(status_code=204)
