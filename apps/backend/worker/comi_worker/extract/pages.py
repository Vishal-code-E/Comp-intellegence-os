"""Deterministic extractors for changelog and product pages. No LLM calls.

Changelog: one field per release entry (title and date). Entries are found by
heading level: the level whose sections most often carry a date or a version.
Product: one field per titled section (heading plus its first sentence or so).

Both return the same shape as the pricing extractor (an ``ExtractionResult``
of fields with ``field_key``, ``normalized()`` and an evidence location), so
observations, evidence and change events are stored the same way.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag

from comi_worker.extract.pricing import _css_path
from comi_worker.normalize import clean_text, slugify

CHANGELOG_VERSION = "changelog-0.1.0"
PRODUCT_VERSION = "product-0.1.0"

MAX_ENTRIES = 50
MAX_SECTIONS = 60
MAX_TITLE = 160
MAX_EXCERPT = 600
MAX_SUMMARY = 280

_DROP = ("script", "style", "noscript", "template", "nav", "footer", "aside", "form", "svg", "iframe")
# Blocks that change on their own and say nothing about the product.
_NOISE = re.compile(r"(^|[\s_-])(cookie|consent|testimonial|carousel|slider|related|newsletter|modal|popup|"
                    r"banner|breadcrumb|blog|customers?-logos?)s?($|[\s_-])", re.I)
_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH = (r"(?P<{0}>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
_DATES = (
    re.compile(r"\b(?P<y>20\d\d)-(?P<n>\d{1,2})-(?P<d>\d{1,2})(?!\d)"),  # also "…-10T09:00Z"
    re.compile(rf"\b{_MONTH.format('m')}\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y>20\d\d)\b", re.I),
    re.compile(rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH.format('m')},?\s+(?P<y>20\d\d)\b", re.I),
    re.compile(rf"\b{_MONTH.format('m')},?\s+(?P<y>20\d\d)\b", re.I),  # a month heading: day 1
)
_VERSION = re.compile(r"(?<![\w.])v?\d+\.\d+(?:\.\d+)*(?:-[a-z0-9.]+)?(?![\w.])", re.I)
# Headings inside a release that group its items; not a title on their own.
_GENERIC = {"added", "changed", "fixed", "removed", "deprecated", "security", "new", "improved", "improvements",
            "fixes", "bug fixes", "bugfixes", "new features", "features", "enhancements", "other", "updates"}


@dataclass
class PageField:
    plan_key: str
    plan_name: str  # the entry or section title
    raw_value: str  # text excerpt, shown as evidence
    kind: str  # release | section
    confidence: float
    evidence_location: str
    method: str
    date: str | None = None
    summary: str | None = None
    # Price columns that do not apply to these pages.
    amount_minor: int | None = None
    currency: str | None = None
    billing_period: str = "none"
    pricing_unit: str = "flat"
    region: str = ""
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def field_key(self) -> str:
        return f"{self.plan_key}|{self.date}" if self.date else self.plan_key

    def normalized(self) -> dict[str, Any]:
        if self.kind == "release":
            # The body is evidence only: rewording an old note is not a change.
            return {"kind": self.kind, "title": self.plan_name, "date": self.date}
        return {"kind": self.kind, "title": self.plan_name, "summary": self.summary}


@dataclass
class PageExtraction:
    parser_version: str
    fields: list[PageField]
    warnings: list[str]
    min_complete: int = 1

    @property
    def status(self) -> str:
        if not self.fields:
            return "empty"
        return "complete" if len(self.fields) >= self.min_complete else "partial"


def item_key(title: str) -> str:
    """A readable key; titles without Latin letters, and long ones, get a hash."""
    slug = slugify(title)
    if slug == "unnamed" or len(slug) > 90 or not title.isascii():
        return f"{slug[:80].rstrip('-')}-{hashlib.sha256(title.encode()).hexdigest()[:10]}"
    return slug


def find_date(text: str) -> tuple[str, str] | None:
    """(ISO date, matched text) of the first absolute date in ``text``."""
    found = [m for p in _DATES if (m := p.search(text))]
    # Earliest wins; the full date beats the month-year inside it.
    for m in sorted(found, key=lambda m: (m.start(), -len(m.group(0)))):
        g = m.groupdict()
        month = int(g["n"]) if g.get("n") else _MONTHS[g["m"][:3].lower()]
        try:
            return datetime(int(g["y"]), month, int(g.get("d") or 1)).date().isoformat(), m.group(0)
        except ValueError:
            continue
    return None


def _soup(html: str | bytes) -> Tag:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(list(_DROP)):
        tag.decompose()
    for tag in soup.find_all("header"):
        if not tag.find_parent(["main", "article"]) and not tag.find("main"):
            tag.decompose()
    for tag in soup.find_all(attrs={"role": ["navigation", "dialog"]}) + soup.find_all(hidden=True):
        if not tag.decomposed:
            tag.decompose()
    return soup.find("main") or soup.body or soup


def _heading_text(tag: Tag) -> str:
    return clean_text(tag.get_text(" ")).strip("#¶ ")[:MAX_TITLE]


def _scope(heading: Tag, root: Tag, level: str) -> Tag:
    """The largest element that holds this heading and no other of its level:
    the entry's own container, or the heading itself when entries are flat."""
    node = heading
    while node is not root and isinstance(node.parent, Tag):
        if len(node.parent.find_all(level, limit=2)) > 1:
            break
        node = node.parent
    return node


def _section_text(heading: Tag, stop: tuple[str, ...], limit: int, first_only: bool = False,
                  within: Tag | None = None) -> str:
    """Text after ``heading`` until the next heading in ``stop``, in page
    order, and not past the end of ``within``."""
    parts: list[str] = []
    size = 0
    for node in heading.next_elements:
        if (isinstance(node, Tag) and node.name in stop) or (within is not None and within not in node.parents):
            break
        if type(node) is not NavigableString or heading in node.parents:
            continue
        text = clean_text(node)
        if not text:
            continue
        parts.append(text)
        size += len(text) + 1
        if size >= limit or (first_only and size >= 40 and node.find_next(string=True) is not None
                             and text.endswith((".", "!", "?"))):
            break
    return clean_text(" ".join(parts))[:limit]


def _own_date(scope: Tag, heading: Tag, title: str, body: str) -> str | None:
    if scope is not heading:
        stamp = scope.find("time", datetime=True)
        if stamp and (found := find_date(str(stamp["datetime"]))):
            return found[0]
    inside = clean_text(scope.get_text(" ")) if scope is not heading else ""
    found = find_date(title) or find_date(inside[:300])
    if found is None:
        # Flat pages: a line that is only a date just above the heading, or the start of the body.
        above = clean_text(heading.find_previous(string=lambda t: bool(t and t.strip())) or "")
        found = find_date(above)
        if found is None or len(above) > len(found[1]) + 4:
            found = find_date(body[:60])
    return found[0] if found else None


def extract_changelog(html: str | bytes) -> PageExtraction:
    root = _soup(html)
    best: list[tuple[Tag, str, str | None, str]] = []
    best_level = ""
    for level in ("h2", "h3", "h4", "h1"):
        headings = root.find_all(level, limit=MAX_ENTRIES * 4)
        if level == "h1" and len(headings) < 2:
            continue  # the page title
        stop = tuple(f"h{i}" for i in range(1, int(level[1]) + 1))
        entries = []
        for heading in headings:
            title = _heading_text(heading)
            scope = _scope(heading, root, level)
            # A heading alone in its wrapper has its body after the wrapper.
            body = (_section_text(heading, stop, MAX_EXCERPT, within=scope) if scope is not heading else "") \
                or _section_text(heading, stop, MAX_EXCERPT)
            date = _own_date(scope, heading, title, body)
            if title and (date or _VERSION.search(title)):
                entries.append((heading, title, date, body))
        if len(entries) > len(best):
            best, best_level = entries, level

    fields: list[PageField] = []
    seen: set[str] = set()

    def add(tag: Tag, title: str, date: str | None, body: str) -> None:
        item = PageField(
            plan_key=item_key(title), plan_name=title, raw_value=body or title, kind="release", date=date,
            confidence=0.9 if date else 0.8, evidence_location=_css_path(tag), method="changelog_headings",
        )
        if item.field_key not in seen and len(fields) < MAX_ENTRIES:
            seen.add(item.field_key)
            fields.append(item)

    for heading, title, date, body in best:
        found = find_date(title)
        rest = clean_text(title.replace(found[1], "")).strip(" -–—:|,()[]") if found else title
        if rest:
            add(heading, rest, date, body)
            continue
        # The heading is only a date: its sub-headings, or its first line, are the releases.
        subs = _sub_headings(heading, best_level)
        named = [s for s in subs if _heading_text(s) and _heading_text(s).lower() not in _GENERIC]
        for sub in named:
            add(sub, _heading_text(sub), date, _section_text(sub, ("h1", "h2", "h3", "h4", "h5"), MAX_EXCERPT))
        if not named and body:
            add(heading, _first_line(heading, best_level) or title, date, body)
    warnings = [] if fields else ["no dated or versioned release entries found"]
    return PageExtraction(CHANGELOG_VERSION, fields, warnings)


def _sub_headings(heading: Tag, level: str) -> list[Tag]:
    n = int(level[1])
    out: list[Tag] = []
    for tag in heading.find_all_next([f"h{i}" for i in range(1, n + 2)]):
        if int(tag.name[1]) <= n:
            break
        out.append(tag)
    return out


def _first_line(heading: Tag, level: str) -> str:
    stop = {f"h{i}" for i in range(1, int(level[1]) + 1)}
    for tag in heading.find_all_next(["li", "p", *stop]):
        if tag.name in stop:
            return ""
        text = clean_text(tag.get_text(" "))
        date = find_date(text)
        if text and not (date and len(text) <= len(date[1]) + 4):
            return text[:MAX_TITLE]
    return ""


def extract_product(html: str | bytes) -> PageExtraction:
    root = _soup(html)
    for tag in root.find_all(attrs={"class": _NOISE}) + root.find_all(id=_NOISE):
        if not tag.decomposed and tag is not root and len(tag.find_all("h2", limit=6)) < 6:
            tag.decompose()
    levels = ("h1", "h2", "h3")
    fields: list[PageField] = []
    seen: set[str] = set()
    for heading in root.find_all(levels):
        title = _heading_text(heading)
        if len(title) < 3:
            continue
        summary = _section_text(heading, (*levels, "h4"), MAX_SUMMARY, first_only=True)
        item = PageField(
            plan_key=item_key(title), plan_name=title, raw_value=summary or title, kind="section",
            summary=summary or None, confidence=0.8, evidence_location=_css_path(heading),
            method="product_sections",
        )
        if item.field_key in seen:
            continue
        seen.add(item.field_key)
        fields.append(item)
        if len(fields) >= MAX_SECTIONS:
            break
    if len(fields) < 2:  # a lone title is a shell or an error page, not a product page
        return PageExtraction(PRODUCT_VERSION, [], ["no product sections found"])
    return PageExtraction(PRODUCT_VERSION, fields, [], min_complete=3)
