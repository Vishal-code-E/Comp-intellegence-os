"""Competitor records. Deleting archives (history and events are kept)."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from comi_contracts.tenant import CompetitorCreate, CompetitorOut, CompetitorUpdate
from comi_core.models import Competitor, Watch, utcnow
from comi_api import entitlements as ent
from comi_api.deps import ALL_ROLES, MANAGE_COMPETITORS, OrgContext, audit, get_session, lock_org, require
from comi_api.errors import not_found

router = APIRouter(prefix="/v1/orgs/{org_id}/competitors", tags=["competitors"])


def get_competitor(db: Session, org_id: uuid.UUID, competitor_id: uuid.UUID, lock: bool = False) -> Competitor:
    stmt = select(Competitor).where(Competitor.id == competitor_id, Competitor.org_id == org_id)
    comp = db.execute(stmt.with_for_update() if lock else stmt).scalar_one_or_none()
    if comp is None:
        raise not_found("competitor")
    return comp


def archive_watches(db: Session, org_id: uuid.UUID, competitor_id: uuid.UUID) -> int:
    return db.execute(
        update(Watch).where(Watch.org_id == org_id, Watch.competitor_id == competitor_id,
                            Watch.status != "archived")
        .values(status="archived", status_reason="competitor archived")
    ).rowcount or 0


@router.get("", response_model=list[CompetitorOut])
def list_competitors(status: Literal["active", "archived", "all"] = "active",
                     ctx: OrgContext = Depends(require(*ALL_ROLES)), db: Session = Depends(get_session)):
    stmt = select(Competitor).where(Competitor.org_id == ctx.org_id)
    if status != "all":
        stmt = stmt.where(Competitor.status == status)
    return db.execute(stmt.order_by(Competitor.name, Competitor.id)).scalars().all()


@router.post("", response_model=CompetitorOut, status_code=201)
def create_competitor(body: CompetitorCreate, request: Request,
                      ctx: OrgContext = Depends(require(*MANAGE_COMPETITORS)), db: Session = Depends(get_session)):
    now = utcnow()
    lock_org(db, ctx.org_id)
    ent.ensure(db, ctx.org_id, ent.COMPETITORS, ent.active_competitors(db, ctx.org_id), now)
    comp = Competitor(org_id=ctx.org_id, name=body.name.strip(),
                      website=str(body.website) if body.website else None)
    db.add(comp)
    db.flush()
    audit(db, request, "competitor.created", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=comp.id,
          details={"name": comp.name})
    db.commit()
    return comp


@router.get("/{competitor_id}", response_model=CompetitorOut)
def read_competitor(competitor_id: uuid.UUID, ctx: OrgContext = Depends(require(*ALL_ROLES)),
                    db: Session = Depends(get_session)):
    return get_competitor(db, ctx.org_id, competitor_id)


@router.patch("/{competitor_id}", response_model=CompetitorOut)
def update_competitor(competitor_id: uuid.UUID, body: CompetitorUpdate, request: Request,
                      ctx: OrgContext = Depends(require(*MANAGE_COMPETITORS)), db: Session = Depends(get_session)):
    lock_org(db, ctx.org_id)
    comp = get_competitor(db, ctx.org_id, competitor_id, lock=True)
    changes: dict[str, object] = {}
    if body.name is not None:
        comp.name = changes["name"] = body.name.strip()
    if "website" in body.model_fields_set:
        comp.website = changes["website"] = str(body.website) if body.website else None
    if body.status is not None and body.status != comp.status:
        if body.status == "active":
            ent.ensure(db, ctx.org_id, ent.COMPETITORS, ent.active_competitors(db, ctx.org_id), utcnow())
        else:
            changes["watches_archived"] = archive_watches(db, ctx.org_id, comp.id)
        comp.status = changes["status"] = body.status
    audit(db, request, "competitor.updated", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=comp.id,
          details=changes)
    db.commit()
    return comp


@router.delete("/{competitor_id}", response_model=CompetitorOut)
def archive_competitor(competitor_id: uuid.UUID, request: Request,
                       ctx: OrgContext = Depends(require(*MANAGE_COMPETITORS)), db: Session = Depends(get_session)):
    """Archive the competitor and all of its watches."""
    lock_org(db, ctx.org_id)
    comp = get_competitor(db, ctx.org_id, competitor_id, lock=True)
    archived = archive_watches(db, ctx.org_id, comp.id)
    comp.status = "archived"
    audit(db, request, "competitor.archived", actor_user_id=ctx.user_id, org_id=ctx.org_id, target=comp.id,
          details={"watches_archived": archived})
    db.commit()
    return comp
