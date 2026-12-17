from pathlib import Path

import httpx

from comi_core.settings import Settings
from comi_worker.discovery import Discovery
from comi_worker.fetch import SafeFetcher

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/sites/discovery"


def crawler(routes, *, resolver=None):
    requests = []

    def request(req):
        assert req.url.host == "93.184.216.34"
        requests.append((req.headers["host"], req.url.path))
        status, body = routes.get(req.url.path, (404, ""))
        if status == 302:
            return httpx.Response(status, headers={"location": body})
        return httpx.Response(status, content=body)

    fetcher = SafeFetcher(
        Settings(max_retries=0, allow_private_hosts=""),
        resolver=resolver or (lambda *_: ["93.184.216.34"]),
        transport=httpx.MockTransport(request),
    )
    return Discovery("vendor.example", fetcher), requests


def test_discovery_ranks_navigation_sitemaps_robots_and_rss():
    run, requests = crawler({
        "/": (200, (FIXTURES / "home.html").read_bytes()),
        "/robots.txt": (200, "User-agent: *\nDisallow: /private/\nSitemap: https://vendor.example/extra.xml"),
        "/sitemap.xml": (200, (FIXTURES / "sitemap.xml").read_bytes()),
        "/pages.xml": (200, (FIXTURES / "pages.xml").read_bytes()),
        "/extra.xml": (200, "<urlset><url><loc>/pricing</loc></url></urlset>"),
        "/updates.xml": (200, "<rss><channel><link>https://vendor.example/news/changelog</link></channel></rss>"),
        "/billing": (200, "<h1>Pricing</h1>"),
        "/pricing": (200, "<h1>Pricing</h1>"),
        "/platform": (200, "<h1>Product</h1>"),
        "/product": (200, "<h1>Product</h1>"),
        "/news/changelog": (200, "<h1>Changelog</h1>"),
    })
    try:
        found, note = run.run()
        assert note is None
        assert [item.url.split("vendor.example")[1] for item in found] == [
            "/pricing", "/billing", "/platform", "/news/changelog", "/product",
        ]
        assert [item.page_type for item in found] == ["pricing", "pricing", "product", "changelog", "product"]
        assert "navigation link" in found[1].reason
        assert "RSS feed" in found[3].reason
        assert all(host == "vendor.example" and not path.startswith("/private/") for host, path in requests)
    finally:
        run.fetcher.close()


def test_discovery_blocks_redirects_to_private_dns_before_transport():
    run, requests = crawler({
        "/pricing": (302, "https://www.vendor.example/pricing"),
        "/plans": (302, "/no/plans"),
        "/robots.txt": (200, "User-agent: *\nDisallow: /no/"),
    }, resolver=lambda host, _: ["127.0.0.1"] if host.startswith("www.") else ["93.184.216.34"])
    try:
        assert run.run()[0] == []
        assert all(host == "vendor.example" and path != "/no/plans" for host, path in requests)
    finally:
        run.fetcher.close()


def test_discovery_halts_at_request_budget_even_on_redirects():
    run, requests = crawler({"/": (302, "/again"), "/again": (302, "/yet-again"), "/yet-again": (200, "")})
    run.budget.remaining = 3
    try:
        assert run.run() == ([], "request_budget_exhausted")
        assert [path for _, path in requests] == ["/robots.txt", "/", "/again"]
    finally:
        run.fetcher.close()


def test_discovery_respects_explicit_robots_block():
    run, requests = crawler({"/robots.txt": (403, "Forbidden")})
    try:
        assert run.run() == ([], "robots_blocked")
        assert requests == [("vendor.example", "/robots.txt")]
    finally:
        run.fetcher.close()
