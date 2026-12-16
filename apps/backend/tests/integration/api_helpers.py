"""Helpers for tenant API tests: one TestClient (cookie jar) per user."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from comi_api.main import app
from comi_core.db import session_scope
from comi_core.models import (
    ChangeEvent, Delivery, Entitlement, ExtractedField, FetchRun, Observation, Outbox, Watch,
)

BASE = "https://testserver"  # session cookies are Secure
PASSWORD = "correct horse battery staple"


@dataclass
class ApiUser:
    client: TestClient
    id: str
    email: str
    csrf: str
    label: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def _h(self, headers: dict[str, str] | None) -> dict[str, str]:
        return {"x-csrf-token": self.csrf, **(headers or {})}

    def get(self, path: str, **kw):
        return self.client.get(path, **kw)

    def post(self, path: str, json: Any = None, headers: dict[str, str] | None = None, **kw):
        return self.client.post(path, json=json, headers=self._h(headers), **kw)

    def patch(self, path: str, json: Any = None, headers: dict[str, str] | None = None, **kw):
        return self.client.patch(path, json=json, headers=self._h(headers), **kw)

    def delete(self, path: str, headers: dict[str, str] | None = None, **kw):
        return self.client.delete(path, headers=self._h(headers), **kw)


def new_client() -> TestClient:
    return TestClient(app, base_url=BASE, follow_redirects=False)


def outbox(topic: str) -> list[dict[str, Any]]:
    with session_scope() as db:
        rows = db.execute(select(Outbox).where(Outbox.topic == topic).order_by(Outbox.created_at)).scalars()
        return [r.payload for r in rows]


def verify_token_for(email: str) -> str:
    return [p for p in outbox("auth.verify_email") if p["email"] == email][-1]["token"]


def invite_token_for(invite_id: str) -> str:
    return next(p["token"] for p in outbox("invite.created") if p["invite_id"] == invite_id)


def register(email: str | None = None, verify: bool = True, label: str = "") -> ApiUser:
    email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
    client = new_client()
    r = client.post("/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert r.status_code == 201, r.text
    me = r.json()
    if verify:
        v = client.post("/v1/auth/verify-email", json={"token": verify_token_for(email)})
        assert v.status_code == 204, v.text
    return ApiUser(client, me["id"], email, me["csrf_token"], label)


def set_limit(org_id: str, metric: str, value: int) -> None:
    with session_scope() as db:
        db.execute(update(Entitlement).where(Entitlement.org_id == uuid.UUID(org_id),
                                             Entitlement.metric == metric).values(limit_value=value))


def create_org(owner: ApiUser, name: str = "Acme Intelligence", **limits: int) -> str:
    r = owner.post("/v1/orgs", json={"name": name})
    assert r.status_code == 201, r.text
    org_id = r.json()["id"]
    for metric, value in limits.items():
        set_limit(org_id, metric, value)
    return org_id


def add_member(owner: ApiUser, org_id: str, role: str, label: str = "") -> ApiUser:
    user = register(label=label or role)
    r = owner.post(f"/v1/orgs/{org_id}/invites", json={"email": user.email, "role": role})
    assert r.status_code == 201, r.text
    a = user.post("/v1/invites/accept", json={"token": invite_token_for(r.json()["id"])})
    assert a.status_code == 200, a.text
    return user


@dataclass
class Team:
    org_id: str
    owner: ApiUser
    admin: ApiUser
    analyst: ApiUser
    viewer: ApiUser
    outsider: ApiUser  # owner of a different org
    outsider_org: str

    def by_role(self) -> dict[str, ApiUser]:
        return {"owner": self.owner, "admin": self.admin, "analyst": self.analyst, "viewer": self.viewer}


ROOMY = dict(seats=100, competitors=500, active_pages=500, checks_per_cycle=1_000_000, min_interval_seconds=3600)


def make_team() -> Team:
    owner = register(label="owner")
    org_id = create_org(owner, **ROOMY)
    team = Team(org_id, owner, add_member(owner, org_id, "admin"), add_member(owner, org_id, "analyst"),
                add_member(owner, org_id, "viewer"), outsider=register(label="outsider"), outsider_org="")
    team.outsider_org = create_org(team.outsider, "Other Org", **ROOMY)
    return team


def seed_event(org_id: str, watch_id: str, *, event_type: str = "price_increase",
               confirmed_at: datetime | None = None, confidence: str = "0.950") -> tuple[str, str]:
    """Insert a confirmed event delivered to ``watch_id``. Returns (delivery_id, event_id)."""
    confirmed_at = confirmed_at or datetime.now(timezone.utc)
    with session_scope() as db:
        watch = db.get(Watch, uuid.UUID(watch_id))
        assert watch is not None
        run = FetchRun(source_id=watch.source_id, slot_key=f"seed:{uuid.uuid4().hex}", status="succeeded")
        db.add(run)
        db.flush()
        observations = []
        for amount in (1900, 2900):
            obs = Observation(source_id=watch.source_id, fetch_run_id=run.id, content_hash=uuid.uuid4().hex,
                              normalized_hash=uuid.uuid4().hex, parser_version="pricing-test", status="complete",
                              field_count=1, evidence_ref=f"sha256:{uuid.uuid4().hex}",
                              captured_at=confirmed_at - timedelta(hours=1))
            db.add(obs)
            db.flush()
            db.add(ExtractedField(
                observation_id=obs.id, field_key="pro|month|USD||seat", plan_key="pro", plan_name="Pro",
                raw_value=f"${amount // 100}/mo", amount_minor=amount, currency="USD", billing_period="month",
                pricing_unit="seat", normalized={"amount_minor": amount}, confidence=Decimal("0.95"),
                evidence_location="div.plan:nth-of-type(2) .price", method="card_heuristic",
            ))
            observations.append(obs)
        event = ChangeEvent(
            source_id=watch.source_id, old_observation_id=observations[0].id,
            new_observation_id=observations[1].id, last_seen_observation_id=observations[1].id,
            event_type=event_type, field_key="pro|month|USD||seat", old_value={"amount_minor": 1900},
            new_value={"amount_minor": 2900}, confidence=Decimal(confidence), confirmation_state="confirmed",
            confirmations=2, confirmed_at=confirmed_at,
        )
        db.add(event)
        db.flush()
        delivery = Delivery(org_id=uuid.UUID(org_id), watch_id=watch.id, event_id=event.id, status="pending")
        db.add(delivery)
        db.flush()
        return str(delivery.id), str(event.id)
