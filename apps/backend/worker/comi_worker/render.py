"""HTTP worker side of the browser boundary. Chromium has no network."""

from __future__ import annotations

import base64
import json
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, BinaryIO

from bs4 import BeautifulSoup

from comi_core.settings import Settings
from comi_worker.extract.pricing import extract_pricing
from comi_worker.fetch import FetchResult, Outcome, RequestBudget, SafeFetcher
from comi_worker.robots import RobotsPolicy
from comi_worker.safety import UnsafeURLError, normalize_url

TIMEOUT_SECONDS = 12  # per render, measured from the browser's "accepted"
QUEUE_WAIT_SECONDS = 30  # waiting behind another render is not charged
MAX_REQUESTS = 24  # forwarded subrequests per render (images/fonts are never fetched)
MAX_HTML = 3_000_000
MAX_MESSAGE = 4 * ((MAX_HTML + 2) // 3) + 32_768
MAX_TRANSFER_BYTES = 8_000_000
FORWARDED_KINDS = frozenset({"document", "script", "stylesheet", "xhr", "fetch"})
FORWARDED_HEADERS = ("content-type", "content-security-policy", "access-control-allow-origin",
                     "access-control-allow-credentials", "x-content-type-options")


@dataclass(frozen=True)
class RenderResult:
    status: str
    html: bytes = b""
    duration_ms: int = 0
    requests: int = 0
    bytes_read: int = 0
    attempted: bool = False


Renderer = Callable[[FetchResult], RenderResult]


# Marks left by frameworks that fill or hydrate the page with JavaScript.
APP_MARKERS = ("#root, #app, #__next, #__nuxt, #___gatsby, #svelte, app-root, [data-reactroot], [ng-version], "
               "script[type=module], script#__NEXT_DATA__, script[src*='/_next/'], script[src*='/_nuxt/']")


def needs_render(result: FetchResult, extract: Callable[[bytes], Any] = extract_pricing) -> bool:
    """Whether the page's content is only there after JavaScript runs: the
    plain HTML yields nothing for this page type, and it was built by a
    JavaScript app or says it needs JavaScript. A server-rendered header and
    menu around an empty price list counts; a plain page without the content
    does not, so it costs no browser time."""
    if result.outcome != Outcome.ok or (result.content_type and "html" not in result.content_type):
        return False
    soup = BeautifulSoup(result.body, "lxml")
    if not soup.find("script"):
        return False
    noscript = soup.find("noscript")
    requires_js = noscript and "javascript" in noscript.get_text(" ", strip=True).lower()
    if not requires_js and soup.select_one(APP_MARKERS) is None:
        return False
    return not extract(result.body).fields


def send(stream: BinaryIO, message: dict) -> None:
    payload = json.dumps(message, ensure_ascii=True, separators=(",", ":")).encode()
    if len(payload) >= MAX_MESSAGE:
        raise ValueError("render message too large")
    stream.write(payload + b"\n")
    stream.flush()


def receive(stream: BinaryIO) -> dict:
    payload = stream.readline(MAX_MESSAGE + 1)
    if not payload or not payload.endswith(b"\n") or len(payload) > MAX_MESSAGE:
        raise ValueError("invalid render message length")
    message = json.loads(payload)
    if not isinstance(message, dict):
        raise ValueError("invalid render message")
    return message


def response(result: FetchResult) -> dict:
    return {
        "status": result.status_code or 200,
        "headers": {key: result.headers[key] for key in FORWARDED_HEADERS
                    if key in result.headers and len(result.headers[key]) < 4096},
        "body": base64.b64encode(result.body).decode("ascii"),
    }


class RenderResources:
    """Serve routed GET requests through the same pinned, robots-aware fetcher."""

    def __init__(self, fetcher: SafeFetcher, initial: FetchResult) -> None:
        self.fetcher = fetcher
        self.initial = initial
        self.robots = RobotsPolicy(fetcher, fetch=self._fetch_robots)
        self.budget = RequestBudget(MAX_REQUESTS)
        self.bytes_read = 0
        self.reason: str | None = None
        self.initial_issued = False
        self.skipped = 0  # subrequests not fetched because of robots or URL policy

    def _fetch_robots(self, url: str, **kwargs) -> FetchResult:
        return self._fetch(url, **kwargs)

    def _fetch(self, url: str, **kwargs) -> FetchResult:
        result = self.fetcher.fetch(url, budget=self.budget, **kwargs)
        self.bytes_read += result.bytes_read
        if result.outcome in (Outcome.rejected, Outcome.blocked):
            self.reason = "render_blocked"
        return result

    def _allowed(self, url: str) -> bool:
        try:
            normalize_url(url)
            return self.robots.check(url).allowed
        except UnsafeURLError:
            return False

    def _robots_allowed(self, url: str) -> bool:
        """Robots and URL policy for a subrequest. A disallowed subrequest is
        simply not fetched and the page may still render without it. An unsafe
        destination or a challenge (also when fetching robots.txt) sets
        ``render_blocked`` in ``_fetch`` and fails the whole render."""
        allowed = self._allowed(url)
        if not allowed:
            self.skipped += 1
        return allowed

    def route(self, url: str, kind: str) -> dict:
        if kind == "document":
            if not self.initial_issued and url == self.initial.final_url:
                self.initial_issued = True
                return response(self.initial)
            return {}
        if kind not in FORWARDED_KINDS - {"document"}:
            return {}
        # Count even failed or blocked calls at the protocol boundary; the
        # fetch budget separately charges network hops and robots requests.
        if self.budget.remaining <= 0 or self.bytes_read >= MAX_TRANSFER_BYTES:
            self.reason = "render_request_limit"
            return {}
        if not self._robots_allowed(url):
            return {}
        limit = min(MAX_HTML, MAX_TRANSFER_BYTES - self.bytes_read)
        if limit <= 0:
            self.reason = "render_request_limit"
            return {}
        result = self._fetch(url, max_bytes=limit, allow_redirect=self._allowed)
        if self.budget.remaining <= 0 and result.outcome != Outcome.ok:
            self.reason = "render_request_limit"
        if result.outcome != Outcome.ok or "attachment" in result.headers.get("content-disposition", "").lower():
            return {}
        # A followed cross-origin redirect must not be presented as a
        # same-origin response to JavaScript.
        if normalize_url(url).origin != normalize_url(result.final_url).origin:
            self.reason = "render_blocked"
            return {}
        return response(result)


def render_remotely(initial: FetchResult, settings: Settings, queue_wait_s: float | None = None) -> RenderResult:
    if not settings.renderer_socket:
        return RenderResult("render_unavailable")
    if (not initial.final_url or len(initial.body) > MAX_HTML
            or "attachment" in initial.headers.get("content-disposition", "").lower()):
        return RenderResult("render_blocked")
    # Revalidate the main document with the stricter browser policy too. The
    # fixture-only private allowlist is always disabled for browser work.
    fetcher = SafeFetcher(settings.model_copy(update={
        "allow_private_hosts": "", "max_retries": 0, "connect_timeout_s": 2.0, "read_timeout_s": 2.0,
    }))
    resources = RenderResources(fetcher, initial)
    started = time.monotonic()
    attempted = False
    status, html = "render_unavailable", b""
    try:
        fetcher._vet(initial.final_url)
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(1)
            connection.connect(settings.renderer_socket)
            with connection.makefile("rwb") as stream:
                send(stream, {"url": initial.final_url, "user_agent": settings.user_agent})
                # The renderer works one page at a time. Until it accepts this
                # job nothing has run, so a wait here is unavailability, not a
                # charged timeout.
                connection.settimeout(QUEUE_WAIT_SECONDS if queue_wait_s is None else queue_wait_s)
                if receive(stream) != {"accepted": True}:
                    raise ConnectionError("renderer did not accept the job")
                attempted = True
                started = time.monotonic()
                resources.budget.deadline = started + TIMEOUT_SECONDS
                for index in range(MAX_REQUESTS + 2):  # initial document + subrequests + result
                    connection.settimeout(max(0.001, TIMEOUT_SECONDS - (time.monotonic() - started)))
                    message = receive(stream)
                    if "url" not in message:
                        status = message.get("status", "render_failed")
                        if status not in {"rendered", "render_timeout", "render_request_limit", "render_failed"}:
                            status = "render_failed"
                        if status == "rendered":
                            html = base64.b64decode(message["html"], validate=True)
                            if len(html) > MAX_HTML:
                                status, html = "render_failed", b""
                        break
                    if index > MAX_REQUESTS:
                        resources.reason = "render_request_limit"
                        break
                    send(stream, resources.route(message["url"], message["kind"]))
    except UnsafeURLError:
        status = "render_blocked"
    except TimeoutError:
        status = "render_timeout" if attempted else "render_unavailable"
    except (OSError, ValueError, KeyError, TypeError):
        status = "render_failed" if attempted else "render_unavailable"
    finally:
        fetcher.close()
    if resources.reason:
        status, html = resources.reason, b""
    duration = min(TIMEOUT_SECONDS * 1000, max(1, int((time.monotonic() - started) * 1000)))
    return RenderResult(status, html, duration, MAX_REQUESTS - resources.budget.remaining,
                        resources.bytes_read, attempted)
