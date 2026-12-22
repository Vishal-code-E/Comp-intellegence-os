"""What each page type extracts and how two observations of it are compared.
A source's ``adapter`` names its page type."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from comi_worker import diff
from comi_worker.extract import pages, pricing


@dataclass(frozen=True)
class Adapter:
    version: str
    extract: Callable[[bytes], Any]
    compare: Callable[[list[diff.FieldSnapshot], list[diff.FieldSnapshot], str], list[diff.Change]]
    # Pricing confirms a whole observation (the same prices seen twice). On
    # pages that keep gaining items, each change is confirmed on its own.
    per_item: bool = True


ADAPTERS = {
    "pricing": Adapter(pricing.PARSER_VERSION, pricing.extract_pricing, diff.compare, per_item=False),
    "product": Adapter(pages.PRODUCT_VERSION, pages.extract_product, diff.compare_sections),
    "changelog": Adapter(pages.CHANGELOG_VERSION, pages.extract_changelog, diff.compare_releases),
}
