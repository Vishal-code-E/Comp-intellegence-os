"""One-box analysis: the user pastes or types one thing and gets a pricing
snapshot back, with no watch or database row needed.

Accepted input:
- a URL or bare domain ("acme.com", "https://acme.com/pricing")
- a competitor name ("acme"): name.com/.io/.ai/.co are checked in DNS; one
  match is analyzed, several are returned for the user to choose, none asks
  for a link
- the pricing page itself, pasted as HTML or as plain text

Fetching reuses the same safety, robots and bounded-fetch rules as monitoring
(one RequestBudget per analysis, robots.txt included), so analysis never
reaches a page that monitoring would refuse. Tracking the result goes through
the normal competitor and watch API, with its entitlements and quotas.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from html import escape
from typing import Any

from comi_worker.extract.pricing import ExtractionResult, PriceField, extract_pricing
from comi_worker.fetch import FetchResult, Outcome, RequestBudget, SafeFetcher
from comi_worker.normalize import PRICE_RE, clean_text
from comi_worker.render import Renderer, RenderResult, needs_render
from comi_worker.robots import RobotsPolicy
from comi_worker.safety import UnsafeURLError, check_url

MAX_INPUT_CHARS = 200_000
MAX_CANDIDATES = 4
NAME_TLDS = ("com", "io", "ai", "co")
PRICING_PATHS = ("/pricing", "/plans")
MAX_REQUESTS = 12  # robots.txt, redirects and retries included
MAX_SECONDS = 25

_DOMAIN_RE = re.compile(r"^(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?(?:[/?#]\S*)?$", re.I)
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9 .&'-]{0,60}$", re.I)
_HTML_RE = re.compile(r"<\s*(html|body|div|section|article|h[1-6]|p|li|table|script)\b", re.I)
_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "JPY": "¥"}
_PERIOD_LABEL = {"month": "/ month", "year": "/ year", "week": "/ week", "one_time": "one-time"}
_UNIT_LABEL = {"per_seat": "per user", "per_site": "per site"}


@dataclass
class Plan:
    name: str
    price: str
    amount_minor: int | None
    currency: str | None
    billing_period: str
    pricing_unit: str
    kind: str
    trial_days: int | None
    confidence: float


@dataclass
class Analysis:
    input_kind: str  # url | name | html | text
    status: str  # complete | partial | empty | blocked | not_found | invalid | choose
    message: str
    source_url: str | None = None
    competitor_name: str | None = None
    candidates: list[str] = field(default_factory=list)  # status "choose": sites to pick from
    plans: list[Plan] = field(default_factory=list)
    highlights: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tried_urls: list[str] = field(default_factory=list)

    @property
    def can_track(self) -> bool:
        return bool(self.source_url and self.plans)

    @property
    def website(self) -> str | None:
        return origin_of(self.source_url) if self.source_url else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_kind": self.input_kind, "status": self.status, "message": self.message,
            "source_url": self.source_url, "can_track": self.can_track,
            "competitor_name": self.competitor_name, "website": self.website, "candidates": self.candidates,
            "plans": [p.__dict__ for p in self.plans], "highlights": self.highlights,
            "warnings": self.warnings, "tried_urls": self.tried_urls,
        }


# ------------------------------------------------------------ input kind


def classify_input(raw: str) -> str:
    value = raw.strip()
    if not value:
        return "invalid"
    if "\n" not in value and " " not in value and (
        re.match(r"^https?://\S+$", value, re.I) or _DOMAIN_RE.match(value)
    ):
        return "url"
    if _HTML_RE.search(value):
        return "html"
    if "\n" not in value and _NAME_RE.match(value) and not PRICE_RE.search(value):
        return "name"
    return "text"


def candidate_urls(raw: str, kind: str) -> list[str]:
    value = raw.strip()
    if kind == "url":
        url = value if re.match(r"^https?://", value, re.I) else f"https://{value}"
        path = re.sub(r"^https?://[^/?#]+", "", url)
        if path in ("", "/"):
            base = url.rstrip("/")
            return [base + p for p in PRICING_PATHS] + [base + "/"]
        return [url]
    if kind == "name":
        slug = re.sub(r"[^a-z0-9-]", "", value.lower().replace(" ", ""))
        if not slug:
            return []
        return [f"https://{slug}.{tld}/pricing" for tld in NAME_TLDS][:MAX_CANDIDATES]
    return []


def origin_of(url: str) -> str:
    m = re.match(r"^(https?://[^/?#]+)", url, re.I)
    return m.group(1).lower() if m else url


def name_from_host(url: str) -> str:
    """"https://www.acme-boards.io/pricing" -> "Acme boards"; IPs stay as they are."""
    host = re.sub(r"^https?://", "", origin_of(url), flags=re.I).split(":")[0].removeprefix("www.")
    if re.fullmatch(r"[\d.]+", host):
        return host
    label = host.split(".")[0] if "." in host else host
    words = label.replace("-", " ").strip()
    return words[:1].upper() + words[1:] if words else host


# ---------------------------------------------------------- pasted text


def text_to_html(text: str) -> str:
    """Turn pasted plain text into plan cards the existing extractor reads.

    A block is a run of non-blank lines. A block that contains a price (or
    Free / Contact sales) becomes a card, titled by its first line without a
    price. If the paste has no blank lines, a new block starts at each short
    line that is followed by a price line."""
    lines = [clean_text(line) for line in text.splitlines()]
    blocks: list[list[str]] = []
    if any(not line for line in lines):
        current: list[str] = []
        for line in lines + [""]:
            if line:
                current.append(line)
            elif current:
                blocks.append(current)
                current = []
    else:
        current = []
        for i, line in enumerate(lines):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if current and not _is_priceish(line) and len(line) <= 40 and _is_priceish(nxt):
                blocks.append(current)
                current = []
            current.append(line)
        if current:
            blocks.append(current)
    cards = []
    for block in blocks:
        if not any(_is_priceish(line) for line in block):
            continue
        title = next((line for line in block if not PRICE_RE.search(line)), None)
        if not title or len(title) > 60:
            continue
        rest = [line for line in block if line is not title]
        price = next((line for line in rest if _is_priceish(line)), "")
        body = "".join(f"<li>{escape(line)}</li>" for line in rest if line is not price)
        cards.append(
            f'<div class="plan"><h3>{escape(title)}</h3><p class="price">{escape(price)}</p><ul>{body}</ul></div>'
        )
    return f"<html><body>{''.join(cards)}</body></html>"


def _is_priceish(line: str) -> bool:
    return bool(PRICE_RE.search(line) or re.search(r"^\s*free\b|contact sales|talk to sales|custom pricing", line, re.I))


# -------------------------------------------------------------- results


def _price_label(f: PriceField) -> str:
    kind = f.extras.get("price_kind", "amount")
    if kind == "free":
        return "Free"
    if kind == "contact_sales":
        return "Contact sales"
    if f.amount_minor is None:
        return f.raw_value
    zero_decimal = f.currency in ("JPY", "KRW")
    value = f.amount_minor if zero_decimal else f.amount_minor / 100
    number = f"{value:,.0f}" if zero_decimal or f.amount_minor % 100 == 0 else f"{value:,.2f}"
    symbol = _SYMBOLS.get(f.currency or "")
    money = f"{symbol}{number}" if symbol else f"{number} {f.currency or ''}".strip()
    parts = [money, _UNIT_LABEL.get(f.pricing_unit, ""), _PERIOD_LABEL.get(f.billing_period, "")]
    return " ".join(p for p in parts if p)


def _plans(result: ExtractionResult) -> list[Plan]:
    return [
        Plan(
            name=f.plan_name, price=_price_label(f), amount_minor=f.amount_minor, currency=f.currency,
            billing_period=f.billing_period, pricing_unit=f.pricing_unit,
            kind=f.extras.get("price_kind", "amount"), trial_days=f.extras.get("trial_days"),
            confidence=f.confidence,
        )
        for f in result.fields
    ]


def highlights(plans: list[Plan]) -> list[str]:
    if not plans:
        return []
    out = [f"{len(plans)} plan{'s' if len(plans) != 1 else ''} found"]
    if any(p.kind == "free" for p in plans):
        out.append("Has a free plan")
    paid = [p for p in plans if p.kind == "amount" and p.amount_minor]
    monthly = [p for p in paid if p.billing_period == "month"] or paid
    if monthly:
        low = min(monthly, key=lambda p: p.amount_minor or 0)
        high = max(monthly, key=lambda p: p.amount_minor or 0)
        out.append(f"Cheapest paid plan: {low.name} at {low.price}")
        if high is not low:
            out.append(f"Most expensive listed: {high.name} at {high.price}")
    if any(p.pricing_unit == "per_seat" for p in paid):
        out.append("Charges per user on at least one plan")
    if any(p.kind == "contact_sales" for p in plans):
        out.append("Has a sales-led (contact us) tier")
    trials = sorted({p.trial_days for p in plans if p.trial_days})
    if trials:
        out.append(f"Free trial: {', '.join(str(t) for t in trials)} days")
    return out


def _from_extraction(kind: str, result: ExtractionResult, url: str | None, tried: list[str]) -> Analysis:
    plans = _plans(result)
    status = result.status
    if status == "empty":
        message = "We couldn't find any pricing plans in that page."
    elif status == "partial":
        message = "We found pricing, but some values were unclear. Check them below."
    else:
        message = "Here's the pricing we found."
    return Analysis(kind, status, message, source_url=url, plans=plans, highlights=highlights(plans),
                    warnings=list(result.warnings), tried_urls=list(tried))


# ----------------------------------------------------------- entrypoint


def analyze(raw: str, fetcher: SafeFetcher, robots: RobotsPolicy | None = None,
            budget: RequestBudget | None = None, renderer: Renderer | None = None) -> Analysis:
    """``renderer`` opens a page whose prices only appear with JavaScript; at
    most one page per analysis."""
    if len(raw) > MAX_INPUT_CHARS:
        return Analysis("invalid", "invalid", "That's too long to analyze. Paste just the pricing section.")
    kind = classify_input(raw)
    if kind == "invalid":
        return Analysis(kind, "invalid", "Paste a pricing page link, a competitor name or the pricing text.")
    if kind == "html":
        return _from_extraction(kind, extract_pricing(raw), None, [])
    if kind == "text":
        return _from_extraction(kind, extract_pricing(text_to_html(raw)), None, [])

    budget = budget or RequestBudget(MAX_REQUESTS, deadline=time.monotonic() + MAX_SECONDS)
    if robots is None:
        def fetch_robots(url: str, **kwargs) -> FetchResult:
            return fetcher.fetch(url, budget=budget, **kwargs)
        robots = RobotsPolicy(fetcher, fetch=fetch_robots)

    if kind == "name":
        name = " ".join(raw.split())
        sites = resolving_sites(candidate_urls(raw, kind), fetcher)
        if not sites:
            return Analysis(kind, "not_found", "We couldn't find a website for that name. "
                            "Paste the pricing page link (or its text) instead.", competitor_name=name)
        if len(sites) > 1:
            return Analysis(kind, "choose", "Several websites match that name. Pick the right one.",
                            competitor_name=name, candidates=sites)
        result = _analyze_urls(kind, candidate_urls(sites[0], "url"), fetcher, robots, budget, renderer)
        result.competitor_name = name
        return result

    result = _analyze_urls(kind, candidate_urls(raw, kind), fetcher, robots, budget, renderer)
    if result.source_url:
        result.competitor_name = name_from_host(result.source_url)
    return result


def resolving_sites(urls: list[str], fetcher: SafeFetcher) -> list[str]:
    """Origins of the candidate URLs whose host resolves to a public address."""
    sites: list[str] = []
    for url in urls:
        try:
            vetted = check_url(url, fetcher.resolver, fetcher.settings.private_host_allowlist)
        except UnsafeURLError:
            continue
        site = origin_of(vetted.url.url)
        if site not in sites:
            sites.append(site)
    return sites


def _analyze_urls(kind: str, urls: list[str], fetcher: SafeFetcher, robots: RobotsPolicy,
                  budget: RequestBudget, renderer: Renderer | None = None) -> Analysis:
    tried: list[str] = []
    notes: list[str] = []
    blocked = False
    needs_js = False
    best: Analysis | None = None
    for url in urls[:MAX_CANDIDATES]:
        if budget.remaining <= 0 or budget.expired():
            notes.append("request budget for this analysis used up")
            break
        try:
            vetted = check_url(url, fetcher.resolver, fetcher.settings.private_host_allowlist)
        except UnsafeURLError as exc:
            notes.append(f"{url}: {exc.reason}")
            if kind == "url" and exc.reason != "dns_failure":
                return Analysis(kind, "invalid", "That link can't be analyzed (it isn't a public web page).",
                                warnings=notes, tried_urls=[url])
            continue
        canonical = vetted.url.url
        tried.append(canonical)
        decision = robots.check(canonical)
        if not decision.allowed:
            blocked = True
            notes.append(f"{canonical}: {decision.reason}")
            continue
        result = fetcher.fetch(canonical, budget=budget)
        if result.outcome == Outcome.blocked:
            blocked = True
            notes.append(f"{canonical}: blocked ({result.error or result.status_code})")
            continue
        if result.outcome != Outcome.ok:
            notes.append(f"{canonical}: {result.outcome.value} ({result.error or result.status_code})")
            continue
        body = result.body
        if not needs_js and needs_render(result):
            needs_js = True
            rendered = renderer(result) if renderer else RenderResult("render_unavailable")
            if rendered.status == "rendered":
                body = rendered.html
            else:
                notes.append(f"{canonical}: {rendered.status}")
        analysis = _from_extraction(kind, extract_pricing(body), result.final_url or canonical, tried)
        if analysis.status == "complete":
            analysis.warnings = notes + analysis.warnings
            return analysis
        if best is None or len(analysis.plans) > len(best.plans):
            best = analysis
    if best is not None and best.plans:
        best.warnings = notes + best.warnings
        best.tried_urls = tried
        return best
    if blocked:
        message = ("That site asks automated tools not to read its pricing page, so we stopped. "
                   "Open the page yourself and paste its text here instead.")
        return Analysis(kind, "blocked", message, warnings=notes, tried_urls=tried)
    if best is not None:
        best.warnings = notes + best.warnings
        best.tried_urls = tried
        if needs_js:
            best.message = "That page loads its prices with JavaScript, and we couldn't read them."
        best.message += " Try pasting the pricing text instead."
        return best
    message = "We couldn't load that page. Check the link, or paste the pricing text instead."
    return Analysis(kind, "not_found", message, warnings=notes, tried_urls=tried)
