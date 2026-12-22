"""Changelog and product pages through the monitoring pipeline and the API."""

import httpx
import pytest
from sqlalchemy import select

from comi_core.models import ChangeEvent, Delivery, PublicSource
from comi_worker.fetch import SafeFetcher
from comi_worker.pipeline import register_source
from comi_worker.robots import RobotsPolicy
from comi_worker.scheduler import WorkItem, execute

from .api_helpers import create_org, register
from .helpers import make_org, make_watch


class Site:
    """One page whose HTML the test sets, checked on demand."""

    def __init__(self, session, settings, evidence, page_type):
        self.html = ""
        self.session, self.evidence, self.checks = session, evidence, 0
        self.fetcher = SafeFetcher(settings, resolver=lambda *_: ["93.184.216.34"], transport=httpx.MockTransport(
            lambda r: httpx.Response(404 if r.url.path == "/robots.txt" else 200, text=self.html,
                                     headers={"content-type": "text/html"})))
        self.robots = RobotsPolicy(self.fetcher)
        self.source = register_source(session, "https://vendor.example/page", self.robots, page_type=page_type)
        self.watch = make_watch(session, make_org(session), self.source)
        session.commit()

    def check(self, html):
        self.html, self.checks = html, self.checks + 1
        return execute(self.session, WorkItem(self.source.id, f"s{self.checks}", [self.watch.id]), self.fetcher,
                       self.robots, self.evidence)

    def delivered(self):
        return [e.new_value["title"] for e in self.session.scalars(
            select(ChangeEvent).join(Delivery, Delivery.event_id == ChangeEvent.id)
            .order_by(ChangeEvent.confirmed_at, ChangeEvent.field_key))]


@pytest.fixture
def site(session, settings, evidence):
    made = []

    def make(page_type):
        made.append(Site(session, settings, evidence, page_type))
        return made[-1]

    yield make
    for s in made:
        s.fetcher.close()


def log(*days):
    return "<main><h1>Changelog</h1>" + "".join(
        f"<article><time datetime='2026-12-{d:02}'>x</time><h2>Release {d}</h2></article>" for d in days) + "</main>"


def test_release_is_confirmed_on_the_second_check_and_delivered_once(site):
    s = site("changelog")
    assert s.check(log(2, 1)).baseline_set
    first = s.check(log(3, 2, 1))
    assert len(first.events_created) == 1 and first.deliveries == 0
    second = s.check(log(3, 2, 1))
    assert len(second.events_confirmed) == 1 and second.deliveries == 1
    assert s.check(log(3, 2, 1)).events_created == []
    assert s.delivered() == ["Release 3"]


def test_a_changelog_that_grows_before_every_check_still_confirms(site):
    s = site("changelog")
    s.check(log(1))
    for newest in range(2, 7):
        s.check(log(*range(newest, 0, -1)))
    # Each entry is confirmed one check after it appeared, exactly once.
    assert s.delivered() == [f"Release {d}" for d in range(2, 6)]


def test_an_entry_seen_once_is_dismissed(site):
    s = site("changelog")
    s.check(log(1))
    s.check(log(2, 1))
    s.check(log(1))
    s.check(log(1))
    assert s.delivered() == []


def test_product_section_change(site):
    def page(text):
        return ("<main><h1>Acme</h1><p>Hi.</p><h2>Boards</h2><p>" + text
                + "</p><h2>Reports</h2><p>Charts.</p></main>")
    s = site("product")
    s.check(page("Plan work."))
    s.check(page("Plan work with AI."))
    s.check(page("Plan work with AI."))
    [event] = s.session.scalars(select(ChangeEvent)).all()
    assert event.event_type == "feature_change" and event.confirmation_state == "confirmed"
    assert event.old_value["summary"] == "Plan work." and event.new_value["summary"] == "Plan work with AI."


def test_page_with_nothing_to_read_is_a_health_issue(site):
    s = site("changelog")
    outcome = s.check("<h1>About us</h1><p>Hello</p>")
    assert outcome.note == "extraction_empty" and not outcome.baseline_set


def test_watch_api_takes_a_page_type(api, session, fixture_server):
    owner = register()
    org = create_org(owner)
    comp = owner.post(f"/v1/orgs/{org}/competitors", json={"name": "Acme"}).json()["id"]
    body = {"competitor_id": comp, "url": f"{fixture_server.base_url}/acme/pricing"}
    path = f"/v1/orgs/{org}/watches"
    assert owner.post(path, json=body).json()["page_type"] == "pricing"
    r = owner.post(path, json={**body, "page_type": "product"})  # same address, read differently
    assert r.status_code == 201 and r.json()["page_type"] == "product"
    assert owner.post(path, json={**body, "page_type": "product"}).json()["code"] == "duplicate_watch"
    assert owner.post(path, json={**body, "page_type": "blog"}).status_code == 422
    assert set(session.scalars(select(PublicSource.adapter))) == {"pricing", "product"}
