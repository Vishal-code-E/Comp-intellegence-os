"""End to end through the real worker pipeline: watch -> manual checks ->
confirmed price change -> tenant feed with before/after evidence."""

from sqlalchemy import func, select

from comi_core.db import session_scope
from comi_core.models import QuotaReservation, UsageLedger

from .api_helpers import create_org, register
from .helpers import control


def test_manual_checks_produce_feed_event_with_evidence(api, fixture_server, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "inline_checks", True)
    monkeypatch.setattr(api, "evidence_dir", str(tmp_path))
    owner = register()
    org_id = create_org(owner)
    other = register()
    other_org = create_org(other)
    comp = owner.post(f"/v1/orgs/{org_id}/competitors", json={"name": "Acme"}).json()["id"]
    watch = owner.post(f"/v1/orgs/{org_id}/watches", json={
        "competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"}).json()
    checks = f"/v1/orgs/{org_id}/watches/{watch['id']}/checks"

    first = owner.post(checks)
    assert first.status_code == 202 and first.json()["status"] == "completed"
    assert owner.get(f"/v1/orgs/{org_id}/watches/{watch['id']}").json()["status"] == "active"  # baseline set
    control(fixture_server, scenario="acme", version="v2")
    assert owner.post(checks).status_code == 202  # change seen once: pending
    assert owner.get(f"/v1/orgs/{org_id}/events").json()["items"] == []
    assert owner.post(checks).status_code == 202  # confirmed on the next check

    feed = owner.get(f"/v1/orgs/{org_id}/events").json()["items"]
    assert [e["event_type"] for e in feed] == ["price_increase"]
    detail = owner.get(f"/v1/orgs/{org_id}/events/{feed[0]['id']}").json()
    assert detail["before"]["field"]["amount_minor"] < detail["after"]["field"]["amount_minor"]
    assert detail["before"]["evidence_ref"] and detail["after"]["evidence_ref"]
    assert detail["after"]["field"]["evidence_location"] and detail["confirmations"] >= 2

    # Each manual check committed exactly one logical unit.
    with session_scope() as db:
        assert db.execute(select(func.count()).select_from(UsageLedger)).scalar_one() == 3
        assert db.execute(select(func.count()).select_from(QuotaReservation)
                          .where(QuotaReservation.status == "committed")).scalar_one() == 3
    assert owner.get(f"/v1/orgs/{org_id}").json()["usage"]["checks_used"] == 3
    # The shared public observation is not visible to an org without a delivery.
    assert other.get(f"/v1/orgs/{other_org}/events").json()["items"] == []
    assert other.get(f"/v1/orgs/{other_org}/events/{feed[0]['id']}").status_code == 404
