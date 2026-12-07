from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

import target_api


@dataclass(frozen=True)
class StoreLocator:
    name: str
    locator_url_template: str
    notes: str


def build_store_locators() -> List[StoreLocator]:
    return [
        StoreLocator(
            name="Target",
            locator_url_template="https://www.target.com/store-locator/find-stores/{zip}",
            notes="Uses Target preferred stores API instead of DOM selectors.",
        )
    ]


def find_stores(
    zip_code: str,
    radius_miles: int,
    enabled_retailers: Optional[Iterable[str]] = None,
    headless: bool = True,
    slow_mode_ms: int = 0,
    limit_per_retailer: int = 5,
) -> List[Dict[str, str]]:
    del radius_miles
    del headless
    del slow_mode_ms

    if enabled_retailers:
        enabled_set = {name.strip().lower() for name in enabled_retailers if name.strip()}
        if "target" not in enabled_set:
            return []

    return target_api.nearby_stores(zip_code=zip_code, limit=limit_per_retailer)
