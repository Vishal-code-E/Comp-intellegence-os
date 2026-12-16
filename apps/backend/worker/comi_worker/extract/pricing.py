"""Deterministic pricing extractor (MON-04 / MON-05). No LLM calls.

Strategies, highest confidence first:
1. schema.org JSON-LD Offer / AggregateOffer / UnitPriceSpecification.
2. Pricing-card heuristics: containers whose class/id/data attributes look
   like plans (plan, tier, pricing-card, price-card, package), each with a
   heading (plan name) and a price expression.

Each field records the raw value, a normalized structure, a confidence score
and an evidence location (CSS-like path). Missing data is reported as
missing, never as a removal.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

from bs4 import BeautifulSoup, Tag

from comi_worker.normalize import (
    CONTACT_RE,
    FREE_RE,
    PRICE_RE,
    clean_text,
    detect_currency,
    detect_period,
    detect_unit,
    normalize_iso_duration,
    parse_amount,
    slugify,
)

PARSER_VERSION = "pricing-0.1.0"

CARD_HINT = re.compile(r"(^|[\s_-])(plan|tier|pricing[-_]?card|price[-_]?card|package|pricing[-_]?tier)s?($|[\s_-])", re.I)
CARD_EXCLUDE = re.compile(r"(toggle|switch|nav|footer|faq|compare|table|header)", re.I)
HEADING_TAGS = ("h1", "h2", "h3", "h4", "h5")
TRIAL_RE = re.compile(r"(\d+)[-\s]?day\s+(free\s+)?trial", re.I)


@dataclass
class PriceField:
    plan_key: str
    plan_name: str
    raw_value: str
    amount_minor: int | None
    currency: str | None
    billing_period: str
    pricing_unit: str
    region: str
    confidence: float
    evidence_location: str
    method: str
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def field_key(self) -> str:
        return "|".join(
            [self.plan_key, self.billing_period, self.currency or "-", self.region or "-", self.pricing_unit]
        )

    def normalized(self) -> dict[str, Any]:
        return {
            "plan_key": self.plan_key,
            "amount_minor": self.amount_minor,
            "currency": self.currency,
            "billing_period": self.billing_period,
            "pricing_unit": self.pricing_unit,
            "region": self.region,
            "price_kind": self.extras.get("price_kind", "amount"),
            "trial_days": self.extras.get("trial_days"),
        }

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["field_key"] = self.field_key
        return data


@dataclass
class ExtractionResult:
    parser_version: str
    fields: list[PriceField]
    warnings: list[str]

    @property
    def status(self) -> str:
        """complete: every card yielded a fully-normalized field. partial: some
        values are unknown or some plan cards had no price. empty: nothing."""
        if not self.fields:
            return "empty"
        incomplete = any(
            f.extras.get("price_kind") == "amount" and (f.currency is None or f.billing_period == "unknown")
            for f in self.fields
        )
        missing = any(w.startswith("no price found") for w in self.warnings)
        return "partial" if incomplete or missing else "complete"


def _css_path(tag: Tag) -> str:
    parts: list[str] = []
    node: Tag | None = tag
    while node is not None and isinstance(node, Tag) and node.name not in ("[document]", "html"):
        ident = node.name
        if node.get("id"):
            ident += f"#{node['id']}"
            parts.append(ident)
            break
        classes = node.get("class") or []
        if classes:
            ident += "." + ".".join(classes[:2])
        parent = node.parent
        if isinstance(parent, Tag):
            siblings = [c for c in parent.find_all(node.name, recursive=False)]
            if len(siblings) > 1:
                ident += f":nth-of-type({siblings.index(node) + 1})"
        parts.append(ident)
        node = parent if isinstance(parent, Tag) else None
    return " > ".join(reversed(parts))


def _attr_text(tag: Tag) -> str:
    values: list[str] = []
    for key in ("class", "id", "data-plan", "data-tier", "data-testid", "itemtype"):
        v = tag.get(key)
        if isinstance(v, list):
            values.extend(v)
        elif v:
            values.append(str(v))
    return " ".join(values)


# ------------------------------------------------------------- JSON-LD


def _iter_jsonld(soup: BeautifulSoup) -> Iterable[tuple[dict[str, Any], str]]:
    for idx, script in enumerate(soup.find_all("script", type="application/ld+json")):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack: list[Any] = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(reversed(item))
            elif isinstance(item, dict):
                yield item, f"script[type=ld+json]:nth({idx + 1})"
                if "@graph" in item:
                    stack.append(item["@graph"])
                for key in ("offers", "hasOfferCatalog", "itemListElement"):
                    children = item.get(key)
                    children = children if isinstance(children, list) else [children]
                    for child in children:
                        if isinstance(child, dict):
                            child.setdefault("__parent_name", item.get("name"))
                            stack.append(child)


def _jsonld_fields(soup: BeautifulSoup) -> list[PriceField]:
    out: list[PriceField] = []
    seen: set[str] = set()
    for item, location in _iter_jsonld(soup):
        if item.get("@type") not in ("Offer", "AggregateOffer"):
            continue
        name = clean_text(str(item.get("name") or item.get("__parent_name") or ""))
        if not name:
            continue
        spec = item.get("priceSpecification")
        if isinstance(spec, list):
            spec = spec[0] if spec else None
        spec = spec if isinstance(spec, dict) else {}
        price = item.get("price", spec.get("price", item.get("lowPrice")))
        currency = detect_currency(str(item.get("priceCurrency") or spec.get("priceCurrency") or ""))
        period = normalize_iso_duration(
            str(spec.get("billingDuration") or spec.get("unitCode") or item.get("unitCode") or "")
        )
        unit_text = str(spec.get("referenceQuantity", {}).get("unitText", "")) if isinstance(
            spec.get("referenceQuantity"), dict
        ) else str(spec.get("unitText") or "")
        amount = parse_amount(str(price), currency) if price is not None else None
        pf = PriceField(
            plan_key=slugify(name), plan_name=name, raw_value=f"{price} {currency or ''}".strip(),
            amount_minor=amount, currency=currency, billing_period=period,
            pricing_unit=detect_unit(unit_text) if unit_text else "flat",
            region=str(item.get("eligibleRegion") or "") if isinstance(item.get("eligibleRegion"), str) else "",
            confidence=0.95 if amount is not None and currency and period != "unknown" else 0.75,
            evidence_location=location, method="jsonld",
            extras={"price_kind": "amount" if amount is not None else "unknown"},
        )
        if pf.field_key not in seen:
            seen.add(pf.field_key)
            out.append(pf)
    return out


# ------------------------------------------------------- card heuristics


def _has_price_text(tag: Tag) -> bool:
    text = clean_text(tag.get_text(" "))
    return bool(PRICE_RE.search(text) or re.search(r"\bfree\b", text, re.I) or CONTACT_RE.search(text))


def _candidate_cards(soup: BeautifulSoup) -> list[Tag]:
    cards: list[Tag] = []
    for tag in soup.find_all(True):
        attrs = _attr_text(tag)
        if not attrs or not CARD_HINT.search(attrs) or CARD_EXCLUDE.search(attrs):
            continue
        if not tag.find(HEADING_TAGS) or not _has_price_text(tag):
            continue
        cards.append(tag)
    # Keep innermost price-bearing containers (a grid "plans" wrapper holds many cards).
    return [c for c in cards if not any(o is not c and c in o.parents for o in cards)]


def _card_fields(soup: BeautifulSoup, default_currency: str | None) -> tuple[list[PriceField], list[str]]:
    fields: list[PriceField] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for card in _candidate_cards(soup):
        heading = card.find(HEADING_TAGS)
        name = clean_text(card.get("data-plan") or (heading.get_text(" ") if heading else ""))
        if not name:
            continue
        text = clean_text(card.get_text(" "))
        location = _css_path(card)
        trial = TRIAL_RE.search(text)
        price_el = card.find(attrs={"class": re.compile(r"price|amount|cost", re.I)}) or card
        price_text = clean_text(price_el.get_text(" "))
        match = PRICE_RE.search(price_text) or PRICE_RE.search(text)
        extras: dict[str, Any] = {"trial_days": int(trial.group(1)) if trial else None}
        if match:
            token = match.group("pre") or match.group("post")
            currency = detect_currency(token, default_currency)
            num = match.group("num") or match.group("num2")
            amount = parse_amount(num, currency)
            raw = match.group(0)
            tail = text[text.find(raw) if raw in text else 0:][:120]
            period = detect_period(tail)
            unit = detect_unit(tail)
            extras["price_kind"] = "amount"
            confidence = 0.85 if period != "unknown" else 0.6
        elif FREE_RE.search(price_text) or re.search(r"\bfree\b", price_text, re.I):
            currency, amount, raw, period, unit = default_currency, 0, "Free", "none", "flat"
            extras["price_kind"] = "free"
            confidence = 0.8
        elif CONTACT_RE.search(price_text):
            currency, amount, raw, period, unit = None, None, price_text[:80], "none", "flat"
            extras["price_kind"] = "contact_sales"
            confidence = 0.7
        else:
            warnings.append(f"no price found in card '{name}' at {location}")
            continue
        pf = PriceField(
            plan_key=slugify(name), plan_name=name, raw_value=raw, amount_minor=amount,
            currency=currency, billing_period=period, pricing_unit=unit, region="",
            confidence=confidence, evidence_location=location, method="card_heuristic", extras=extras,
        )
        if pf.field_key in seen:
            warnings.append(f"duplicate field {pf.field_key} ignored")
            continue
        seen.add(pf.field_key)
        fields.append(pf)
    return fields, warnings


def extract_pricing(html: str | bytes, default_currency: str | None = None) -> ExtractionResult:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "template"]):
        if tag.name == "script" and tag.get("type") == "application/ld+json":
            continue
        tag.decompose()
    jsonld = _jsonld_fields(soup)
    if jsonld:
        return ExtractionResult(PARSER_VERSION, jsonld, [])
    fields, warnings = _card_fields(soup, default_currency)
    if not fields:
        warnings.append("no pricing fields extracted")
    return ExtractionResult(PARSER_VERSION, fields, warnings)
