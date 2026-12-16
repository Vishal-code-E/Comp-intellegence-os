import uuid
from datetime import datetime, timedelta, timezone

import httpx

from comi_core.models import Competitor, Entitlement, Organization, Watch


def control(server, **params):
    httpx.get(f"{server.base_url}/__control", params=params, trust_env=False).raise_for_status()


def stats(server):
    return httpx.get(f"{server.base_url}/__stats", trust_env=False).json()


def make_org(session, name="Org", checks=1000):
    org = Organization(name=name)
    session.add(org)
    session.flush()
    session.add(Entitlement(org_id=org.id, metric="checks_per_cycle", limit_value=checks, source="plan",
                            effective_from=datetime.now(timezone.utc) - timedelta(days=1)))
    session.flush()
    return org


def make_watch(session, org, source, interval=86400, due=None):
    comp = Competitor(org_id=org.id, name=f"Competitor {uuid.uuid4().hex[:6]}")
    session.add(comp)
    session.flush()
    w = Watch(org_id=org.id, competitor_id=comp.id, source_id=source.id, interval_seconds=interval,
              next_due_at=due or datetime.now(timezone.utc) - timedelta(minutes=1),
              created_at=datetime.now(timezone.utc) - timedelta(days=1))
    session.add(w)
    session.flush()
    return w
