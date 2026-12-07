from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

import config
import target_api

USER_DATA_DIR = "browser_profile"

STATUS_SCORES = target_api.STATUS_SCORES

CONFIDENCE_SCORES = {
    "high": 2,
    "medium": 1,
    "low": 0,
}


@dataclass(frozen=True)
class Retailer:
    name: str
    home_url: str
    location_mode: str
    notes: str


def build_retailers() -> List[Retailer]:
    return [
        Retailer(
            name="Target",
            home_url="https://www.target.com/",
            location_mode="api",
            notes="Uses Target's structured search and fulfillment APIs. No manual browser profile setup required.",
        )
    ]


def _filter_retailers(retailers: Iterable[Retailer], enabled: Optional[Iterable[str]]) -> List[Retailer]:
    if not enabled:
        return list(retailers)
    enabled_set = {name.strip().lower() for name in enabled if name.strip()}
    return [retailer for retailer in retailers if retailer.name.lower() in enabled_set]


def run_checks(
    zip_code: str,
    radius_miles: int,
    products: Iterable[str],
    headless: bool,
    enabled_retailers: Optional[Iterable[str]] = None,
    slow_mode_ms: int = 0,
) -> List[Dict[str, str]]:
    del radius_miles
    del headless
    del slow_mode_ms

    retailers = _filter_retailers(build_retailers(), enabled_retailers)
    if not retailers:
        return []

    results, _stores = target_api.check_inventory(
        zip_code=zip_code,
        products=products,
        store_limit=getattr(config, "STORE_LIMIT", 5),
    )
    return results
