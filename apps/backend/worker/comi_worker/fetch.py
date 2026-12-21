"""Bounded, SSRF-safe HTTP fetching (MON-03, Section 09).

* Each hop is vetted by ``safety.check_url``; the connection goes to a vetted
  IP address (Host header and TLS SNI keep the real hostname), so DNS
  rebinding between check and connect is not possible.
* Redirects are followed manually, re-vetting every hop.
* Response size is bounded after decompression; timeouts are explicit.
* Conditional GET via If-None-Match / If-Modified-Since.
* Transient failures retry with exponential backoff and jitter. Explicit
  blocking (401/403, CAPTCHA challenge pages) stops immediately: no bypass.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable
from urllib.parse import urljoin

import httpx

from comi_core.settings import Settings, get_settings
from comi_worker.hostlimit import HostLimiter
from comi_worker.safety import Resolver, UnsafeURLError, VettedDestination, check_url, system_resolver

REDIRECT_CODES = {301, 302, 303, 307, 308}
TRANSIENT_CODES = {408, 425, 429, 500, 502, 503, 504}
BLOCK_CODES = {401, 403, 451}
CHALLENGE_MARKERS = (
    b"captcha", b"cf-challenge", b"challenge-platform", b"attention required",
    b"are you a robot", b"verify you are human", b"px-captcha",
)
ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5"


class Outcome(str, Enum):
    ok = "ok"
    not_modified = "not_modified"
    blocked = "blocked"  # explicit blocking / challenge: stop, no bypass
    rejected = "rejected"  # URL safety violation (SSRF)
    not_found = "not_found"  # 404 / 410: health issue, not a competitor event
    failed = "failed"  # transient errors exhausted or other HTTP error


@dataclass
class FetchResult:
    outcome: Outcome
    requested_url: str
    final_url: str | None = None
    status_code: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    bytes_read: int = 0
    duration_ms: int = 0
    http_requests: int = 0
    attempts: int = 0
    redirects: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")

    @property
    def last_modified(self) -> str | None:
        return self.headers.get("last-modified")

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")


class _TooLarge(Exception):
    pass


@dataclass
class RequestBudget:
    """Shared by a bounded collection, including robots, redirects and retries."""

    remaining: int
    deadline: float | None = None

    def expired(self) -> bool:
        return self.deadline is not None and time.monotonic() >= self.deadline

    def take(self) -> bool:
        if self.remaining <= 0 or self.expired():
            return False
        self.remaining -= 1
        return True


class SafeFetcher:
    def __init__(
        self,
        settings: Settings | None = None,
        resolver: Resolver = system_resolver,
        sleep: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.resolver = resolver
        self.sleep = sleep
        self.host_limiter = HostLimiter(self.settings, sleep=sleep)
        timeout = httpx.Timeout(
            connect=self.settings.connect_timeout_s,
            read=self.settings.read_timeout_s,
            write=self.settings.read_timeout_s,
            pool=self.settings.connect_timeout_s,
        )
        # trust_env=False: never pick up ambient proxy settings; egress is explicit.
        self.client = httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport or httpx.HTTPTransport(retries=0),
        )

    def close(self) -> None:
        self.client.close()

    # ------------------------------------------------------------ public

    def fetch(
        self,
        url: str,
        etag: str | None = None,
        last_modified: str | None = None,
        max_bytes: int | None = None,
        *,
        budget: RequestBudget | None = None,
        allow_redirect: Callable[[str], bool] | None = None,
    ) -> FetchResult:
        started = time.monotonic()
        result = FetchResult(outcome=Outcome.failed, requested_url=url)
        attempts = 0
        while True:
            attempts += 1
            result = self._fetch_once(url, etag, last_modified, max_bytes, result, budget, allow_redirect)
            result.attempts = attempts
            transient = result.outcome == Outcome.failed and (
                result.status_code is None or result.status_code in TRANSIENT_CODES
            )
            if (not transient or attempts > self.settings.max_retries
                    or (budget and (budget.remaining <= 0 or budget.expired()))):
                break
            self.sleep(self._backoff(attempts, result.headers.get("retry-after")))
        result.duration_ms = int((time.monotonic() - started) * 1000)
        return result

    # ----------------------------------------------------------- helpers

    @staticmethod
    def _backoff(attempt: int, retry_after: str | None) -> float:
        base = min(30.0, 0.5 * (2 ** (attempt - 1)))
        if retry_after and retry_after.isdigit():
            base = min(60.0, max(base, float(retry_after)))
        return base + random.uniform(0, base / 2)

    def _vet(self, url: str) -> VettedDestination:
        return check_url(url, self.resolver, self.settings.private_host_allowlist)

    def _fetch_once(
        self,
        url: str,
        etag: str | None,
        last_modified: str | None,
        max_bytes: int | None,
        result: FetchResult,
        budget: RequestBudget | None,
        allow_redirect: Callable[[str], bool] | None,
    ) -> FetchResult:
        limit = max_bytes or self.settings.max_response_bytes
        current = url
        redirects: list[str] = []
        for _hop in range(self.settings.max_redirects + 1):
            if budget and (budget.remaining <= 0 or budget.expired()):
                result.error = "request_budget_exhausted"
                return result
            try:
                dest = self._vet(current)
            except UnsafeURLError as exc:
                return FetchResult(
                    outcome=Outcome.rejected, requested_url=url, final_url=current,
                    http_requests=result.http_requests, bytes_read=result.bytes_read,
                    redirects=redirects, error=str(exc),
                )
            if redirects and allow_redirect is not None and not allow_redirect(dest.url.url):
                return FetchResult(
                    outcome=Outcome.rejected, requested_url=url, final_url=current,
                    http_requests=result.http_requests, bytes_read=result.bytes_read,
                    redirects=redirects, error="redirect_disallowed",
                )
            headers = {
                "Host": dest.url.origin.split("://", 1)[1],
                "User-Agent": self.settings.user_agent,
                "Accept": ACCEPT,
                "Accept-Encoding": "gzip, deflate",
            }
            # Conditional headers only for the originally requested resource.
            if not redirects:
                if etag:
                    headers["If-None-Match"] = etag
                if last_modified:
                    headers["If-Modified-Since"] = last_modified
            address = dest.addresses[0]
            ip_host = f"[{address}]" if ":" in address else address
            target = f"{dest.url.scheme}://{ip_host}:{dest.url.port}{dest.url.path_query}"
            extensions = {"sni_hostname": dest.url.host} if dest.url.scheme == "https" else {}
            if budget is not None and not budget.take():
                result.error = "request_budget_exhausted"
                return result
            if not self.host_limiter.acquire(dest.url.host):
                # Transient (no status code): fetch() retries with backoff.
                return FetchResult(
                    outcome=Outcome.failed, requested_url=url, final_url=current,
                    http_requests=result.http_requests, bytes_read=result.bytes_read,
                    redirects=redirects, error="host_rate_limited",
                )
            result.http_requests += 1
            try:
                with self.client.stream("GET", target, headers=headers, extensions=extensions) as resp:
                    status = resp.status_code
                    resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                    if status in REDIRECT_CODES and "location" in resp_headers:
                        redirects.append(current)
                        try:
                            current = urljoin(dest.url.url, resp_headers["location"])
                        except ValueError:
                            return FetchResult(
                                outcome=Outcome.rejected, requested_url=url,
                                http_requests=result.http_requests, bytes_read=result.bytes_read,
                                redirects=redirects, error="invalid_redirect",
                            )
                        continue
                    body = b""
                    if status != 304:
                        body = self._read_bounded(resp, limit, budget)
                    result.bytes_read += len(body)
            except TimeoutError:
                return FetchResult(
                    outcome=Outcome.failed, requested_url=url, final_url=current,
                    http_requests=result.http_requests, bytes_read=result.bytes_read,
                    redirects=redirects, error="request_deadline_exceeded",
                )
            except _TooLarge:
                return FetchResult(
                    outcome=Outcome.failed, requested_url=url, final_url=current, status_code=200,
                    http_requests=result.http_requests, bytes_read=result.bytes_read + limit,
                    redirects=redirects, error=f"response exceeds {limit} bytes",
                )
            except httpx.HTTPError as exc:
                return FetchResult(
                    outcome=Outcome.failed, requested_url=url, final_url=current,
                    http_requests=result.http_requests, bytes_read=result.bytes_read,
                    redirects=redirects, error=f"{type(exc).__name__}: {exc}",
                )
            return self._classify(url, current, status, resp_headers, body, redirects, result)
        return FetchResult(
            outcome=Outcome.failed, requested_url=url, final_url=current,
            http_requests=result.http_requests, bytes_read=result.bytes_read,
            redirects=redirects, error="too many redirects",
        )

    @staticmethod
    def _read_bounded(resp: httpx.Response, limit: int, budget: RequestBudget | None = None) -> bytes:
        chunks: list[bytes] = []
        total = 0
        # iter_bytes yields decoded (decompressed) data: bounds decompression bombs too.
        for chunk in resp.iter_bytes():
            if budget and budget.expired():
                raise TimeoutError
            total += len(chunk)
            if total > limit:
                raise _TooLarge()
            chunks.append(chunk)
        return b"".join(chunks)

    @staticmethod
    def _classify(
        url: str, final: str, status: int, headers: dict[str, str], body: bytes,
        redirects: list[str], result: FetchResult,
    ) -> FetchResult:
        base = dict(
            requested_url=url, final_url=final, status_code=status, headers=headers, body=body,
            bytes_read=result.bytes_read, http_requests=result.http_requests, redirects=redirects,
        )
        if status == 304:
            return FetchResult(outcome=Outcome.not_modified, **base)
        lowered = body[:20000].lower()
        challenge = any(m in lowered for m in CHALLENGE_MARKERS)
        if status in BLOCK_CODES or (challenge and status >= 400):
            return FetchResult(outcome=Outcome.blocked, error=f"blocked (HTTP {status})", **base)
        if 200 <= status < 300:
            if challenge and len(body) < 20000 and b"<form" in lowered:
                return FetchResult(outcome=Outcome.blocked, error="challenge page", **base)
            return FetchResult(outcome=Outcome.ok, **base)
        if status in (404, 410):
            return FetchResult(outcome=Outcome.not_found, error=f"HTTP {status}", **base)
        return FetchResult(outcome=Outcome.failed, error=f"HTTP {status}", **base)
