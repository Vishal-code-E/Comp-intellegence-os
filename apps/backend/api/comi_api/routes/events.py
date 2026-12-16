"""Intelligence feed: confirmed change events as delivered to this org's
watches. Public observations are shared, but an org only sees events that
were delivered to one of its own watches."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, select, tuple_
from sqlalchemy.orm import Session

from comi_contracts.tenant import (
    ChangeType, EventPage, EvidenceField, EvidenceSide, FeedEvent, FeedEventDetail,
)
from comi_core.models import (
    ChangeEvent, Competitor, Delivery, ExtractedField, Observation, PublicSource, Watch,
)
from comi_api.deps import ALL_ROLES, OrgContext, get_session, require
from comi_api.errors import ApiError, not_found

router = APIRouter(prefix="/v1/orgs/{org_id}/events", tags=["events"])


def _base(org_id: uuid.UUID) -> Select:
    return (
        select(Delivery, ChangeEvent, Watch, Competitor, PublicSource)
        .join(ChangeEvent, ChangeEvent.id == Delivery.event_id)
        .join(Watch, Watch.id == Delivery.watch_id)
        .join(Competitor, Competitor.id == Watch.competitor_id)
        .join(PublicSource, PublicSource.id == ChangeEvent.source_id)
        .where(Delivery.org_id == org_id, Watch.org_id == org_id, ChangeEvent.confirmation_state == "confirmed")
    )


def _feed(d: Delivery, e: ChangeEvent, w: Watch, c: Competitor, s: PublicSource) -> dict:
    return dict(
        id=d.id, event_id=e.id, watch_id=w.id, competitor_id=c.id, competitor_name=c.name,
        source_url=s.canonical_url, event_type=e.event_type, field_key=e.field_key, old_value=e.old_value,
        new_value=e.new_value, confidence=float(e.confidence), first_seen_at=e.first_seen_at,
        confirmed_at=e.confirmed_at,
    )


def _encode_cursor(confirmed_at: datetime, delivery_id: uuid.UUID) -> str:
    raw = json.dumps({"t": confirmed_at.isoformat(), "id": str(delivery_id)}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return datetime.fromisoformat(data["t"]), uuid.UUID(data["id"])
    except (ValueError, KeyError, TypeError):
        raise ApiError(422, "invalid_cursor", "cursor is malformed", [{"loc": ["query", "cursor"]}])


@router.get("", response_model=EventPage)
def list_events(
    type: list[ChangeType] | None = Query(default=None, description="Repeat to match several types"),
    competitor_id: uuid.UUID | None = None,
    watch_id: uuid.UUID | None = None,
    since: datetime | None = Query(default=None, description="confirmed_at >= since"),
    until: datetime | None = Query(default=None, description="confirmed_at < until"),
    min_confidence: float | None = Query(default=None, ge=0, le=1),
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = None,
    ctx: OrgContext = Depends(require(*ALL_ROLES)),
    db: Session = Depends(get_session),
):
    """Newest first, ordered by (confirmed_at, id) so pages are stable."""
    stmt = _base(ctx.org_id)
    if type:
        stmt = stmt.where(ChangeEvent.event_type.in_(type))
    if competitor_id:
        stmt = stmt.where(Watch.competitor_id == competitor_id)
    if watch_id:
        stmt = stmt.where(Delivery.watch_id == watch_id)
    if since:
        stmt = stmt.where(ChangeEvent.confirmed_at >= since)
    if until:
        stmt = stmt.where(ChangeEvent.confirmed_at < until)
    if min_confidence is not None:
        stmt = stmt.where(ChangeEvent.confidence >= min_confidence)
    if cursor:
        at, did = _decode_cursor(cursor)
        stmt = stmt.where(tuple_(ChangeEvent.confirmed_at, Delivery.id) < tuple_(at, did))
    rows = db.execute(stmt.order_by(ChangeEvent.confirmed_at.desc(), Delivery.id.desc()).limit(limit + 1)).all()
    items = [FeedEvent(**_feed(*r)) for r in rows[:limit]]
    next_cursor = _encode_cursor(rows[limit - 1][1].confirmed_at, rows[limit - 1][0].id) if len(rows) > limit else None
    return EventPage(items=items, next_cursor=next_cursor)


def _side(db: Session, observation_id: uuid.UUID, field_key: str) -> EvidenceSide:
    obs = db.get(Observation, observation_id)
    assert obs is not None
    field = db.execute(
        select(ExtractedField).where(ExtractedField.observation_id == obs.id, ExtractedField.field_key == field_key)
    ).scalar_one_or_none()
    return EvidenceSide(observation_id=obs.id, captured_at=obs.captured_at, parser_version=obs.parser_version,
                        evidence_ref=obs.evidence_ref,
                        field=EvidenceField.model_validate(field) if field else None)


@router.get("/{event_id}", response_model=FeedEventDetail)
def read_event(event_id: uuid.UUID, ctx: OrgContext = Depends(require(*ALL_ROLES)),
               db: Session = Depends(get_session)):
    """``event_id`` is the feed item ``id`` (the delivery). Includes the
    before/after observations and the extracted field with its evidence
    location on each side."""
    row = db.execute(_base(ctx.org_id).where(Delivery.id == event_id)).first()
    if row is None:
        raise not_found("event")
    event: ChangeEvent = row[1]
    return FeedEventDetail(
        **_feed(*row), confirmations=event.confirmations,
        before=_side(db, event.old_observation_id, event.field_key),
        after=_side(db, event.new_observation_id, event.field_key),
    )
