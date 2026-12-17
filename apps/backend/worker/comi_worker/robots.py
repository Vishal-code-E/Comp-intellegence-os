"""robots.txt policy checks (MON-01, Section 09 crawler policy).

Follows RFC 9309 status handling with one conservative deviation:
* 2xx: parse and obey.
* 404/410 and other 4xx: robots unavailable -> allowed (RFC 9309 2.3.1.3),
  EXCEPT 401/403 which we treat as explicit blocking (stop; no bypass).
* 5xx / network failure: assume complete disallow (RFC 9309 2.3.1.4).
Results are cached per origin for up to 24 hours. Robots permission is not
treated as permission to collect; terms review is recorded separately.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.robotparser import RobotFileParser

from comi_worker.fetch import FetchResult, Outcome, SafeFetcher
from comi_worker.safety import normalize_url

ROBOTS_MAX_BYTES = 500_000  # RFC 9309 requires parsing at least 500 KiB
CACHE_TTL_S = 24 * 3600


@dataclass(frozen=True)
class RobotsDecision:
    allowed: bool
    reason: str
    status_code: int | None = None
    blocked: bool = False  # explicit blocking rather than a disallow rule


class RobotsPolicy:
    def __init__(self, fetcher: SafeFetcher, clock=time.monotonic,
                 fetch: Callable[..., FetchResult] | None = None) -> None:
        self.fetcher = fetcher
        self.fetch = fetch or fetcher.fetch
        self.clock = clock
        self._cache: dict[str, tuple[float, RobotFileParser | None, RobotsDecision | None]] = {}

    @property
    def agent_token(self) -> str:
        return self.fetcher.settings.user_agent.split("/", 1)[0].strip()

    def check(self, url: str) -> RobotsDecision:
        normalized = normalize_url(url, allow_ports_for=self.fetcher.settings.private_host_allowlist)
        origin = normalized.origin
        cached = self._cache.get(origin)
        if cached is None or self.clock() - cached[0] > CACHE_TTL_S:
            cached = (self.clock(), *self._load(origin))
            self._cache[origin] = cached
        _, parser, fixed = cached
        if fixed is not None:
            return fixed
        assert parser is not None
        allowed = parser.can_fetch(self.agent_token, normalized.url)
        return RobotsDecision(
            allowed=allowed, reason="robots_allow" if allowed else "robots_disallow", status_code=200
        )

    def sitemaps(self, url: str) -> list[str]:
        self.check(url)
        origin = normalize_url(url, allow_ports_for=self.fetcher.settings.private_host_allowlist).origin
        _, parser, _ = self._cache[origin]
        return (parser.site_maps() or []) if parser is not None else []

    def _load(self, origin: str) -> tuple[RobotFileParser | None, RobotsDecision | None]:
        result = self.fetch(origin + "/robots.txt", max_bytes=ROBOTS_MAX_BYTES)
        if result.outcome == Outcome.rejected:
            return None, RobotsDecision(False, f"robots_url_rejected: {result.error}")
        if result.outcome == Outcome.blocked:
            return None, RobotsDecision(
                False, "robots_blocked", status_code=result.status_code, blocked=True
            )
        status = result.status_code
        if result.outcome == Outcome.ok and status is not None and 200 <= status < 300:
            parser = RobotFileParser()
            text = result.body.decode("utf-8", errors="replace")
            parser.parse(text.splitlines())
            return parser, None
        if status is not None and 400 <= status < 500:
            return None, RobotsDecision(True, "robots_unavailable", status_code=status)
        return None, RobotsDecision(
            False, f"robots_unreachable: {result.error or status}", status_code=status
        )
