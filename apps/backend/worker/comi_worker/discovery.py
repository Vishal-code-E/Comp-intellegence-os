"""Bounded, tenant-requested discovery of public watch suggestions."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from celery.exceptions import SoftTimeLimitExceeded
from lxml import etree
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from comi_core.models import Competitor, DiscoveryJob, FetchRun, PublicSource, utcnow
from comi_worker.fetch import FetchResult, Outcome, RequestBudget, SafeFetcher
from comi_worker.ledger import allocate_costs, record_resources
from comi_worker.pipeline import source_key
from comi_worker.robots import RobotsPolicy
from comi_worker.safety import UnsafeURLError, normalize_url

MAX_PAGES = 12  # homepage plus candidate verifications
MAX_REQUESTS = 28  # includes failed HTTP exchanges, redirects and robots
MAX_DOCUMENTS = 6  # sitemap/index children and advertised RSS/Atom feeds combined
MAX_LINKS = 2_000
MAX_SECONDS = 60  # wall clock for the whole crawl; the Celery soft limit is 90 s
PAGE_TYPES = {
    "pricing": ("pricing", "price", "prices", "plan", "plans"),
    "product": ("product", "products", "features", "platform", "solutions"),
    "changelog": ("changelog", "changes", "releases", "release notes", "what's new", "whats new"),
}
COMMON_PATHS = ("/pricing", "/plans", "/changelog", "/releases")


@dataclass(frozen=True)
class Candidate:
    url: str
    page_type: str
    score: int
    reason: str


def _classify(text: str) -> set[str]:
    words = " " + " ".join(text.lower().replace("-", " ").replace("_", " ").split()) + " "
    return {kind for kind, terms in PAGE_TYPES.items() if any(f" {term} " in words for term in terms)}


def _xml_links(body: bytes):
    """Parse sitemap or feed XML with entity resolution and networking disabled."""
    try:
        root = etree.fromstring(body, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return []
    tag = etree.QName(root).localname
    patterns = {
        "sitemapindex": ("sitemap", "loc", "sitemap index", True),
        "urlset": ("url", "loc", "sitemap", False),
        "rss": ("channel", "link", "RSS feed", False),
        "feed": ("", "link", "Atom feed", False),
    }
    if tag not in patterns:
        return []
    parent, child, reason, recurse = patterns[tag]
    path = f"{{*}}{parent}/{{*}}{child}" if parent else f"{{*}}{child}"
    return [
        (node.get("href") or node.text or "", reason, recurse)
        for node in root.iterfind(path)
        if node.get("rel", "alternate") == "alternate"
    ][:MAX_LINKS]


class Discovery:
    def __init__(self, website: str, fetcher: SafeFetcher) -> None:
        if "://" not in website:
            website = "https://" + website
        self.root = normalize_url(website, allow_ports_for=fetcher.settings.private_host_allowlist).origin + "/"
        self.host = urlsplit(self.root).hostname.removeprefix("www.")
        self.fetcher = fetcher
        self.budget = RequestBudget(MAX_REQUESTS, deadline=time.monotonic() + MAX_SECONDS)
        self.bytes_read = 0
        self.robots = RobotsPolicy(fetcher, fetch=self._fetch_robots)

    def _spent(self) -> bool:
        return self.budget.remaining <= 0 or self.budget.expired()

    def _scoped_url(self, url: str, base: str | None = None) -> str | None:
        try:
            if base:
                url = urljoin(base, url.strip())
            normalized = normalize_url(url, allow_ports_for=self.fetcher.settings.private_host_allowlist)
        except ValueError:
            return None
        if normalized.host in {self.host, "www." + self.host}:
            return normalized.url
        return None

    def _allowed(self, url: str) -> bool:
        return bool(self._scoped_url(url) and self.robots.check(url).allowed)

    def _fetch_robots(self, url: str, **kwargs) -> FetchResult:
        result = self.fetcher.fetch(url, budget=self.budget,
                                    allow_redirect=lambda url: bool(self._scoped_url(url)), **kwargs)
        self.bytes_read += result.bytes_read
        return result

    def _fetch(self, url: str) -> FetchResult | None:
        if self._spent() or not self._allowed(url):
            return None
        result = self.fetcher.fetch(url, budget=self.budget, allow_redirect=self._allowed)
        self.bytes_read += result.bytes_read
        return result if result.outcome == Outcome.ok else None

    def run(self) -> tuple[list[Candidate], str | None]:
        if not self.robots.check(self.root).allowed:
            # A disallowed homepage can still have allowed child pages.
            homepage = None
        else:
            homepage = self._fetch(self.root)
        base = homepage.final_url if homepage else self.root
        sitemap_urls = [urljoin(base, "/sitemap.xml"), *self.robots.sitemaps(self.root)]
        if urlsplit(base).netloc != urlsplit(self.root).netloc:
            sitemap_urls.extend(self.robots.sitemaps(base))
        documents = deque((base, url, 0) for url in sitemap_urls)
        signals: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)

        def suggest(origin: str, link: str, label: str, reason: str, weight: int) -> None:
            url = self._scoped_url(link, origin)
            if not url or len(signals) >= MAX_LINKS:
                return
            path = urlsplit(url).path.replace("/", " ").replace(".", " ")
            for kind in _classify(path) | _classify(label):
                signals[url, kind][reason] = weight

        if homepage:
            soup = BeautifulSoup(homepage.body, "lxml")
            for anchor in soup.find_all("a", href=True, limit=MAX_LINKS):
                nav = anchor.find_parent(["nav", "header"]) or anchor.find_parent(attrs={"role": "navigation"})
                label = anchor.get_text(" ", strip=True) or anchor.get("aria-label", "")
                suggest(base, anchor["href"], label, "navigation link" if nav else "homepage link", 50 if nav else 30)
            for feed in soup.find_all("link", href=True, limit=20):
                if "alternate" in feed.get("rel", ()) and feed.get("type") in {
                    "application/rss+xml", "application/atom+xml"
                }:
                    documents.append((base, feed["href"], 0))

        seen = set()
        while documents and len(seen) < MAX_DOCUMENTS and not self._spent():
            origin, link, depth = documents.popleft()
            url = self._scoped_url(link, origin)
            if not url or url in seen:
                continue
            seen.add(url)
            result = self._fetch(url)
            if result:
                for link, reason, recurse in _xml_links(result.body):
                    if recurse and depth < 2:
                        documents.append((result.final_url, link, depth + 1))
                    elif not recurse:
                        suggest(result.final_url, link, "", reason, 35)

        for path in COMMON_PATHS:
            suggest(base, path, "", "common path", 20)

        ranked = sorted(signals, key=lambda key: (-sum(signals[key].values()), key))
        verified: dict[str, Candidate] = {}
        checked = {self.root, base}
        for url, kind in ranked:
            if len(checked) >= MAX_PAGES or self._spent():
                break
            if url in checked:
                continue
            checked.add(url)
            result = self._fetch(url)
            if not result or result.final_url in {self.root, base}:
                continue
            if result.content_type and "html" not in result.content_type:
                continue
            soup = BeautifulSoup(result.body, "lxml")
            heading = " ".join(tag.get_text(" ", strip=True) for tag in soup.find_all(["title", "h1"], limit=5))
            reasons = signals[url, kind]
            score = sum(reasons.values())
            reason = ", ".join(sorted(reasons))
            if kind in _classify(heading):
                score += 20
                reason += ", matching page title or heading"
            candidate = Candidate(result.final_url, kind, score, reason)
            previous = verified.get(candidate.url)
            if previous is None or previous.score < score:
                verified[candidate.url] = candidate

        note = ("request_budget_exhausted" if self.budget.remaining <= 0
                else "discovery_deadline_reached" if self.budget.expired() else None)
        if not verified and not self.robots.check(self.root).allowed:
            note = note or self.robots.check(self.root).reason
        return sorted(verified.values(), key=lambda item: (-item.score, item.url)), note


def execute_discovery(session: Session, job_id: uuid.UUID, fetcher: SafeFetcher) -> str:
    job = session.get(DiscoveryJob, job_id, with_for_update=True)
    if job is None or job.status != "queued":
        return "missing" if job is None else job.status
    comp = session.get(Competitor, job.competitor_id)
    if comp is None or comp.org_id != job.org_id or comp.status != "active" or comp.website != job.website:
        job.status, job.reason = "failed", "competitor_changed"
        return job.status

    started = time.monotonic()
    try:
        crawler = Discovery(job.website, fetcher)
    except UnsafeURLError as exc:
        job.status, job.reason = "failed", exc.reason
        return job.status
    try:
        candidates, note = crawler.run()
    except SoftTimeLimitExceeded:
        candidates, note = [], "discovery_timeout"

    # Use a distinct inventory entry for discovery costs. Only explicit watch
    # creation registers the actual candidate for monitoring.
    key = source_key(crawler.root, "", "", "http", "discovery-v1")
    session.execute(
        insert(PublicSource).values(
            source_key=key, canonical_url=crawler.root, host=crawler.host, extractor_version="discovery-v1",
            adapter="discovery",
        ).on_conflict_do_nothing(index_elements=["source_key"])
    )
    source_id = session.scalar(select(PublicSource.id).where(PublicSource.source_key == key))
    run = FetchRun(
        source_id=source_id, slot_key=f"discovery:{job.id}", attempt=1,
        status="failed" if note == "discovery_timeout" else "succeeded",
        http_requests=MAX_REQUESTS - crawler.budget.remaining, bytes=crawler.bytes_read,
        duration_ms=max(1, int((time.monotonic() - started) * 1000)), finished_at=utcnow(), error=note,
    )
    session.add(run)
    session.flush()
    record_resources(session, run, fetcher.settings.rate_card_version)
    allocate_costs(session, run, [job.org_id])
    job.candidates = [asdict(candidate) for candidate in candidates]
    job.status, job.reason = ("failed" if note == "discovery_timeout" else "completed"), note
    return job.status


def fetcher_for_discovery(settings) -> SafeFetcher:
    """Short timeouts and no retries: discovery is a bounded, best-effort crawl."""
    return SafeFetcher(settings.model_copy(update={"max_retries": 0, "read_timeout_s": 4.0,
                                                   "connect_timeout_s": 3.0}))


def run_discovery_job(job_id: uuid.UUID) -> str:
    """Run one queued job in its own transaction (Celery task and inline mode)."""
    from comi_core.db import session_scope
    from comi_core.settings import get_settings

    fetcher = fetcher_for_discovery(get_settings())
    try:
        try:
            with session_scope() as session:
                return execute_discovery(session, job_id, fetcher)
        except SoftTimeLimitExceeded:
            with session_scope() as session:
                job = session.get(DiscoveryJob, job_id, with_for_update=True)
                if job is not None and job.status == "queued":
                    job.status, job.reason = "failed", "discovery_timeout"
            return "failed"
    finally:
        fetcher.close()
