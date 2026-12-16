"""Normalization of commercial values (MON-05). Raw values are preserved
separately; money is integer minor units (never floats)."""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

CURRENCY_SYMBOLS = {
    "$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "A$": "AUD",
    "C$": "CAD", "CA$": "CAD", "AU$": "AUD", "NZ$": "NZD", "R$": "BRL", "CHF": "CHF", "kr": "SEK",
    "zł": "PLN", "₩": "KRW", "₽": "RUB", "₺": "TRY", "₪": "ILS", "S$": "SGD", "HK$": "HKD",
    "MX$": "MXN",
}
ISO_CODES = {
    "USD", "EUR", "GBP", "JPY", "INR", "AUD", "CAD", "NZD", "BRL", "CHF", "SEK", "NOK", "DKK",
    "PLN", "KRW", "RUB", "TRY", "ILS", "SGD", "HKD", "MXN", "ZAR", "CNY",
}
ZERO_DECIMAL = {"JPY", "KRW"}

_SYMBOL_RE = "|".join(re.escape(s) for s in sorted(CURRENCY_SYMBOLS, key=len, reverse=True))
_ISO_RE = "|".join(sorted(ISO_CODES))
_NUM = r"\d{1,3}(?:[,.\s]\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
PRICE_RE = re.compile(
    rf"(?P<pre>{_SYMBOL_RE}|\b(?:{_ISO_RE})\b)\s?(?P<num>{_NUM})"
    rf"|(?P<num2>{_NUM})\s?(?P<post>{_SYMBOL_RE}|\b(?:{_ISO_RE})\b)"
)
FREE_RE = re.compile(r"^\s*(free|\$?0(?:\.00)?)\s*(forever)?\s*$", re.I)
CONTACT_RE = re.compile(r"contact|custom|talk to sales|get a quote|let'?s talk", re.I)

PERIOD_PATTERNS = [
    ("month", re.compile(r"/\s*mo\b|/\s*month|per\s+month|monthly|a month|\bmo\b|billed monthly", re.I)),
    ("year", re.compile(r"/\s*yr\b|/\s*year|per\s+year|annually|yearly|a year|billed annually|/\s*annum", re.I)),
    ("week", re.compile(r"/\s*wk\b|/\s*week|per\s+week|weekly", re.I)),
    ("one_time", re.compile(r"one[-\s]?time|lifetime|once", re.I)),
]
UNIT_PATTERNS = [
    ("per_seat", re.compile(r"per\s+(user|seat|member|editor)|/\s*(user|seat|member|editor)\b", re.I)),
    ("per_site", re.compile(r"per\s+(site|website|project)|/\s*(site|project)\b", re.I)),
    ("per_1k_units", re.compile(r"per\s+1,?000|/\s*1k\b", re.I)),
]


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return value or "unnamed"


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def detect_currency(token: str | None, default: str | None = None) -> str | None:
    if not token:
        return default
    token = token.strip()
    if token.upper() in ISO_CODES:
        return token.upper()
    return CURRENCY_SYMBOLS.get(token, default)


def parse_amount(num: str, currency: str | None) -> int | None:
    """Parse a localized number into integer minor units."""
    num = num.replace(" ", " ").replace(" ", "")
    if "," in num and "." in num:
        # whichever comes last is the decimal separator
        if num.rfind(",") > num.rfind("."):
            num = num.replace(".", "").replace(",", ".")
        else:
            num = num.replace(",", "")
    elif "," in num:
        head, _, tail = num.rpartition(",")
        num = f"{head.replace(',', '')}.{tail}" if len(tail) in (1, 2) else num.replace(",", "")
    elif num.count(".") > 1 or (num.count(".") == 1 and len(num.rpartition(".")[2]) == 3):
        num = num.replace(".", "")
    try:
        value = Decimal(num)
    except InvalidOperation:
        return None
    exponent = 0 if currency in ZERO_DECIMAL else 2
    return int((value * (10**exponent)).quantize(Decimal(1)))


def detect_period(text: str) -> str:
    for name, pattern in PERIOD_PATTERNS:
        if pattern.search(text):
            return name
    return "unknown"


def detect_unit(text: str) -> str:
    for name, pattern in UNIT_PATTERNS:
        if pattern.search(text):
            return name
    return "flat"


def normalize_iso_duration(value: str | None) -> str:
    """Map schema.org billingDuration / unitCode to a period."""
    if not value:
        return "unknown"
    v = value.strip().upper()
    return {
        "P1M": "month", "MON": "month", "MONTH": "month",
        "P1Y": "year", "ANN": "year", "YEAR": "year", "P12M": "year",
        "P1W": "week", "WEE": "week", "WEEK": "week",
    }.get(v, "unknown")
