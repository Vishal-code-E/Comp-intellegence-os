"""URL validation, normalization and SSRF controls (MON-01, Section 09).

Every hop (initial URL, each redirect, robots.txt) passes through
``check_url``: only http(s), no credentials, default ports only, and every
DNS answer must be a public address. The fetcher then connects to one of the
vetted addresses directly, so a second DNS lookup cannot rebind the
destination.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from typing import Callable
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

ALLOWED_SCHEMES = {"http", "https"}
DEFAULT_PORTS = {"http": 80, "https": 443}

# Query parameters that never change page content; everything else is kept
# ("preserve meaningful query parameters").
TRACKING_PARAMS = {
    "gclid", "fbclid", "msclkid", "dclid", "yclid", "mc_cid", "mc_eid", "_hsenc", "_hsmi",
    "ref", "ref_src", "igshid",
}
TRACKING_PREFIXES = ("utm_",)

BLOCKED_HOSTNAMES = {
    "localhost", "localhost.localdomain", "metadata", "metadata.google.internal",
    "instance-data", "instance-data.ec2.internal",
}
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".intranet", ".lan", ".home.arpa")

# Ranges that are not covered (or not reliably covered) by ipaddress flags.
EXTRA_BLOCKED_NETWORKS = [
    ipaddress.ip_network("100.64.0.0/10"),  # carrier-grade NAT
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("198.18.0.0/15"),  # benchmarking
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64, embedded IPv4 checked separately
    ipaddress.ip_network("64:ff9b:1::/48"),
    ipaddress.ip_network("2002::/16"),  # 6to4
    ipaddress.ip_network("fd00:ec2::/32"),  # AWS IMDS IPv6
]


class UnsafeURLError(ValueError):
    """Raised when a URL or its destination violates the collection policy."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class NormalizedURL:
    url: str
    scheme: str
    host: str  # IDNA (ASCII) lowercase host
    port: int
    path_query: str  # path plus ?query, for request lines

    @property
    def origin(self) -> str:
        default = DEFAULT_PORTS[self.scheme]
        port = "" if self.port == default else f":{self.port}"
        return f"{self.scheme}://{self.host}{port}"


@dataclass(frozen=True)
class VettedDestination:
    url: NormalizedURL
    addresses: tuple[str, ...]


Resolver = Callable[[str, int], list[str]]


def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURLError("dns_failure", f"{host}: {exc}") from exc
    return sorted({info[4][0] for info in infos})


def _canonical_query(query: str) -> str:
    pairs = parse_qsl(query, keep_blank_values=True)
    kept = [
        (k, v)
        for k, v in pairs
        if k.lower() not in TRACKING_PARAMS and not k.lower().startswith(TRACKING_PREFIXES)
    ]
    kept.sort()
    return urlencode(kept, doseq=True)


def _canonical_path(path: str) -> str:
    if not path:
        return "/"
    segments: list[str] = []
    for seg in path.split("/"):
        if seg == "..":
            if len(segments) > 1:
                segments.pop()
        elif seg != ".":
            segments.append(seg)
    path = "/".join(segments) or "/"
    if not path.startswith("/"):
        path = "/" + path
    # Re-quote consistently: decode then quote, keeping reserved characters.
    return quote(unquote(path), safe="/:@!$&'()*+,;=-._~%")


def normalize_url(raw: str, allow_ports_for: set[str] | None = None) -> NormalizedURL:
    """Normalize a user supplied URL or raise UnsafeURLError (no network access)."""
    raw = (raw or "").strip()
    if not raw or len(raw) > 2048:
        raise UnsafeURLError("invalid_url", "empty or too long")
    if any(ord(c) < 0x20 for c in raw) or "\\" in raw:
        raise UnsafeURLError("invalid_url", "control characters or backslash")
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise UnsafeURLError("invalid_url", str(exc)) from exc
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError("unsafe_scheme", scheme or "missing")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UnsafeURLError("credentials_in_url")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UnsafeURLError("invalid_url", "missing host")
    try:
        ipaddress.ip_address(host)
        ascii_host = host
    except ValueError:
        try:
            ascii_host = host.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise UnsafeURLError("invalid_host", host) from exc
    try:
        port = parts.port or DEFAULT_PORTS[scheme]
    except ValueError as exc:
        raise UnsafeURLError("invalid_port", str(exc)) from exc
    allow_ports_for = allow_ports_for or set()
    if port != DEFAULT_PORTS[scheme] and ascii_host not in allow_ports_for:
        raise UnsafeURLError("non_default_port", str(port))

    path = _canonical_path(parts.path)
    query = _canonical_query(parts.query)
    default = DEFAULT_PORTS[scheme]
    netloc_host = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
    netloc = netloc_host if port == default else f"{netloc_host}:{port}"
    url = urlunsplit((scheme, netloc, path, query, ""))
    path_query = path + (f"?{query}" if query else "")
    return NormalizedURL(url=url, scheme=scheme, host=ascii_host, port=port, path_query=path_query)


def is_public_address(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public_address(str(ip.ipv4_mapped))
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            return False
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    ):
        return False
    return not any(ip in net for net in EXTRA_BLOCKED_NETWORKS if net.version == ip.version)


def check_url(
    raw: str,
    resolver: Resolver = system_resolver,
    private_allowlist: set[str] | None = None,
) -> VettedDestination:
    """Normalize, resolve and vet a URL. Raises UnsafeURLError on any violation.

    ``private_allowlist`` lists hostnames that may resolve to private
    addresses (deterministic fixture server only). Never set it in production.
    """
    allow = private_allowlist or set()
    url = normalize_url(raw, allow_ports_for=allow)
    if url.host not in allow:
        if url.host in BLOCKED_HOSTNAMES or url.host.endswith(BLOCKED_SUFFIXES):
            raise UnsafeURLError("blocked_hostname", url.host)
        if "." not in url.host and ":" not in url.host:
            raise UnsafeURLError("blocked_hostname", f"{url.host} (single label)")
    addresses = resolver(url.host, url.port)
    if not addresses:
        raise UnsafeURLError("dns_failure", f"{url.host}: no addresses")
    if url.host not in allow:
        bad = [a for a in addresses if not is_public_address(a)]
        if bad:
            # Every answer must be public; a single private answer rejects the URL.
            raise UnsafeURLError("non_public_address", f"{url.host} -> {', '.join(bad)}")
    return VettedDestination(url=url, addresses=tuple(addresses))
