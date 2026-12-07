from __future__ import annotations

import html
import json
import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlencode, quote_plus
from urllib.request import Request, urlopen

TARGET_SEARCH_PAGE = "https://www.target.com/s?searchTerm={query}"
TARGET_API_BASE = "https://api.target.com"
TARGET_REDSKY_BASE = "https://redsky.target.com"
TARGET_CDUI_BASE = "https://cdui-orchestrations.target.com"
TARGET_TIMEOUT_SECONDS = 30

TARGET_STOPWORDS = {
    "a",
    "and",
    "box",
    "bottle",
    "cans",
    "ct",
    "each",
    "fl",
    "for",
    "oz",
    "of",
    "pack",
    "pk",
    "soda",
    "sugar",
    "the",
    "with",
}

TARGET_TOKEN_SYNONYMS = {
    "coke": {"coke", "coca", "cola", "coca-cola"},
    "krimpets": {"krimpets", "krimpet"},
}

STATUS_SCORES = {
    "IN_STOCK": 3,
    "LIMITED_STOCK": 2,
    "DELIVERY_ONLY": 1,
    "OUT_OF_STOCK": 0,
    "UNKNOWN": -1,
    "NO_MATCH": -1,
    "ERROR": -1,
}


@dataclass(frozen=True)
class TargetStore:
    store_id: str
    name: str
    address: str
    city: str
    state: str
    postal_code: str
    latitude: float
    longitude: float

    @property
    def store_url(self) -> str:
        return f"https://www.target.com/store-locator/find-stores/{self.postal_code[:5]}"


def _request(url: str) -> Request:
    return Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json, text/html;q=0.9,*/*;q=0.8",
        },
    )


def _fetch_text(url: str) -> str:
    with urlopen(_request(url), timeout=TARGET_TIMEOUT_SECONDS) as response:
        return response.read().decode("utf-8", errors="ignore")


def _fetch_json(url: str) -> dict:
    with urlopen(_request(url), timeout=TARGET_TIMEOUT_SECONDS) as response:
        return json.load(response)


def _extract_api_key(page_html: str) -> str:
    match = re.search(r'apiKey\\":\\"([a-f0-9]{40})\\"', page_html)
    if not match:
        raise ValueError("Unable to extract Target API key from page HTML.")
    return match.group(1)


def _normalize_text(value: str) -> str:
    value = html.unescape(value or "").lower()
    value = value.replace("&", " and ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _significant_tokens(value: str) -> List[str]:
    return [
        token
        for token in _normalize_text(value).split()
        if token and token not in TARGET_STOPWORDS and not token.isdigit()
    ]


def _token_in_title(token: str, title_tokens: Sequence[str], title_text: str) -> bool:
    synonyms = TARGET_TOKEN_SYNONYMS.get(token, {token})
    if any(synonym in title_tokens for synonym in synonyms):
        return True
    return any(synonym in title_text for synonym in synonyms)


def _candidate_score(query: str, title: str) -> Tuple[float, float]:
    query_tokens = _significant_tokens(query)
    title_tokens = _significant_tokens(title)
    title_text = _normalize_text(title)
    if not query_tokens:
        return 0.0, 0.0

    matched_tokens = sum(1 for token in query_tokens if _token_in_title(token, title_tokens, title_text))
    coverage = matched_tokens / len(query_tokens)
    ratio = SequenceMatcher(None, _normalize_text(query), title_text).ratio()
    return coverage, ratio


def _pick_best_product(query: str, products: Sequence[dict]) -> Tuple[Optional[dict], List[str]]:
    ranked: List[Tuple[float, float, dict]] = []
    for product in products:
        title = product.get("item", {}).get("product_description", {}).get("title", "")
        coverage, ratio = _candidate_score(query, title)
        ranked.append((coverage, ratio, product))

    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    near_matches = [
        html.unescape(item[2].get("item", {}).get("product_description", {}).get("title", ""))
        for item in ranked[:3]
        if item[2].get("item", {}).get("product_description", {}).get("title")
    ]

    if not ranked:
        return None, near_matches

    best_coverage, best_ratio, best_product = ranked[0]
    if best_coverage < 1.0 or best_ratio < 0.45:
        return None, near_matches
    return best_product, near_matches


def _format_address(address: dict) -> str:
    parts = [
        address.get("address_line1", "").strip(),
        address.get("city", "").strip(),
        address.get("region", "").strip(),
        address.get("postal_code", "").strip(),
    ]
    return ", ".join(part for part in parts if part)


def _distance_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    radius_miles = 3958.8
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return f"{radius_miles * c:.1f} mi"


def _preferred_stores(api_key: str, zip_code: str, limit: int, visitor_id: str) -> List[TargetStore]:
    stores_url = (
        f"{TARGET_API_BASE}/location_fulfillment_aggregations/v1/preferred_stores?"
        f"{urlencode({'key': api_key, 'zipcode': zip_code})}"
    )
    store_refs = _fetch_json(stores_url).get("preferred_stores", [])

    stores: List[TargetStore] = []
    for store_ref in store_refs[:limit]:
        store_id = store_ref.get("location_id")
        if not store_id:
            continue
        details_url = (
            f"{TARGET_REDSKY_BASE}/redsky_aggregations/v1/web/store_location_v1?"
            f"{urlencode({'store_id': store_id, 'key': api_key, 'visitor_id': visitor_id, 'channel': 'WEB', 'page': '/'})}"
        )
        store = _fetch_json(details_url).get("data", {}).get("store", {})
        address = store.get("mailing_address", {})
        geofence = store.get("geofence", {})
        stores.append(
            TargetStore(
                store_id=str(store.get("store_id", store_id)),
                name=store.get("location_name", store_ref.get("location_names", [{}])[0].get("name", f"Target {store_id}")),
                address=_format_address(address),
                city=address.get("city", ""),
                state=address.get("region", ""),
                postal_code=address.get("postal_code", ""),
                latitude=float(geofence.get("latitude", 0.0) or 0.0),
                longitude=float(geofence.get("longitude", 0.0) or 0.0),
            )
        )
    return stores


def _search_products(
    api_key: str,
    visitor_id: str,
    query: str,
    zip_code: str,
    primary_store: TargetStore,
    stores: Sequence[TargetStore],
) -> List[dict]:
    store_ids = ",".join(store.store_id for store in stores)
    params = {
        "key": api_key,
        "platform": "WEB",
        "sapphire_channel": "WEB",
        "sapphire_page": f"/s/{query}",
        "channel": "WEB",
        "page": f"/s/{query}",
        "visitor_id": visitor_id,
        "purchasable_store_ids": store_ids,
        "latitude": f"{primary_store.latitude:.3f}",
        "longitude": f"{primary_store.longitude:.3f}",
        "scheduled_delivery_store_id": primary_store.store_id,
        "state": primary_store.state or "IN",
        "store_id": primary_store.store_id,
        "zip": zip_code,
        "has_pending_inputs": "false",
        "offset": 0,
        "keyword": query,
        "count": 24,
        "default_purchasability_filter": "true",
        "include_sponsored": "true",
        "new_search": "true",
        "spellcheck": "true",
        "store_ids": store_ids,
        "include_data_source_modules": "true",
        "query_string": f"searchTerm={query}",
        "timezone": "America/New_York",
    }
    url = f"{TARGET_CDUI_BASE}/cdui_orchestrations/v1/pages/slp?{urlencode(params)}"
    data = _fetch_json(url)
    return (
        data.get("data_source_modules", [{}])[0]
        .get("module_data", {})
        .get("search_response", {})
        .get("products", [])
    )


def _fetch_fulfillment(
    api_key: str,
    visitor_id: str,
    product_tcin: str,
    zip_code: str,
    store: TargetStore,
) -> dict:
    params = {
        "key": api_key,
        "tcins": product_tcin,
        "store_id": store.store_id,
        "zip": zip_code,
        "state": store.state or "IN",
        "latitude": f"{store.latitude:.3f}",
        "longitude": f"{store.longitude:.3f}",
        "scheduled_delivery_store_id": store.store_id,
        "paid_membership": "false",
        "base_membership": "false",
        "card_membership": "false",
        "required_store_id": store.store_id,
        "visitor_id": visitor_id,
        "channel": "WEB",
        "page": "/",
    }
    url = f"{TARGET_REDSKY_BASE}/redsky_aggregations/v1/web/product_summary_with_fulfillment_v1?{urlencode(params)}"
    data = _fetch_json(url)
    summaries = data.get("data", {}).get("product_summaries", [])
    if not summaries:
        raise ValueError(f"No fulfillment payload returned for TCIN {product_tcin}.")
    return summaries[0]


def _status_from_fulfillment(summary: dict) -> Tuple[str, str, str, float]:
    fulfillment = summary.get("fulfillment", {})
    store_options = fulfillment.get("store_options", [])
    store_option = store_options[0] if store_options else {}
    pickup_status = store_option.get("order_pickup", {}).get("availability_status", "UNKNOWN")
    in_store_status = store_option.get("in_store_only", {}).get("availability_status", "UNKNOWN")
    delivery_status = fulfillment.get("scheduled_delivery", {}).get("availability_status", "UNKNOWN")
    quantity = float(store_option.get("location_available_to_promise_quantity", 0.0) or 0.0)

    if pickup_status == "IN_STOCK" or in_store_status == "IN_STOCK":
        status = "LIMITED_STOCK" if 0 < quantity <= 2 else "IN_STOCK"
    elif pickup_status == "OUT_OF_STOCK" and in_store_status == "OUT_OF_STOCK" and delivery_status == "IN_STOCK":
        status = "DELIVERY_ONLY"
    elif pickup_status == "OUT_OF_STOCK" and in_store_status == "OUT_OF_STOCK" and delivery_status == "OUT_OF_STOCK":
        status = "OUT_OF_STOCK"
    else:
        status = "UNKNOWN"

    details = (
        f"Target fulfillment API: pickup={pickup_status}, in_store={in_store_status}, "
        f"delivery={delivery_status}, qty={quantity:.0f}."
    )
    return status, details, "low" if status == "UNKNOWN" else "high", quantity


def nearby_stores(zip_code: str, limit: int = 5) -> List[dict]:
    query = quote_plus("Coca-Cola")
    page_html = _fetch_text(TARGET_SEARCH_PAGE.format(query=query))
    api_key = _extract_api_key(page_html)
    visitor_id = uuid.uuid4().hex.upper()
    stores = _preferred_stores(api_key=api_key, zip_code=zip_code, limit=limit, visitor_id=visitor_id)
    if not stores:
        return []

    origin = stores[0]
    return [
        {
            "retailer": "Target",
            "store_name": store.name,
            "address": store.address,
            "distance": _distance_miles(origin.latitude, origin.longitude, store.latitude, store.longitude)
            if store.latitude and store.longitude and origin.latitude and origin.longitude
            else "",
            "store_url": store.store_url,
            "details": "Nearby Target store from Target preferred stores lookup.",
            "zip_code": zip_code,
            "radius_miles": "",
            "run_at": datetime.now(timezone.utc).isoformat(),
        }
        for store in stores
    ]


def check_inventory(zip_code: str, products: Iterable[str], store_limit: int = 5) -> Tuple[List[Dict[str, str]], List[dict]]:
    products = list(products)
    if not products:
        return [], []

    page_html = _fetch_text(TARGET_SEARCH_PAGE.format(query=quote_plus(products[0])))
    api_key = _extract_api_key(page_html)
    visitor_id = uuid.uuid4().hex.upper()
    stores = _preferred_stores(api_key=api_key, zip_code=zip_code, limit=store_limit, visitor_id=visitor_id)
    run_at = datetime.now(timezone.utc).isoformat()

    if not stores:
        return (
            [
                {
                    "retailer": "Target",
                    "product": product,
                    "matched_product": "",
                    "store_name": "",
                    "address": "",
                    "status": "ERROR",
                    "score": str(STATUS_SCORES["ERROR"]),
                    "confidence": "low",
                    "details": "Target did not return any nearby stores for this ZIP code.",
                    "url": TARGET_SEARCH_PAGE.format(query=quote_plus(product)),
                    "location_mode": "api",
                    "location_notes": "Using Target preferred stores API.",
                    "zip_code": zip_code,
                    "radius_miles": "",
                    "run_at": run_at,
                }
                for product in products
            ],
            [],
        )

    primary_store = stores[0]
    store_rows = [
        {
            "retailer": "Target",
            "store_name": store.name,
            "address": store.address,
            "distance": _distance_miles(primary_store.latitude, primary_store.longitude, store.latitude, store.longitude)
            if store.latitude and store.longitude and primary_store.latitude and primary_store.longitude
            else "",
            "store_url": store.store_url,
            "details": "Nearby Target store from Target preferred stores lookup.",
            "zip_code": zip_code,
            "radius_miles": "",
            "run_at": run_at,
        }
        for store in stores
    ]

    results: List[Dict[str, str]] = []
    for product in products:
        try:
            search_results = _search_products(
                api_key=api_key,
                visitor_id=visitor_id,
                query=product,
                zip_code=zip_code,
                primary_store=primary_store,
                stores=stores,
            )
            best_product, near_matches = _pick_best_product(product, search_results)
            if not best_product:
                details = "No Target result matched all major query terms."
                if near_matches:
                    details = f"{details} Closest matches: {', '.join(near_matches)}."
                results.append(
                    {
                        "retailer": "Target",
                        "product": product,
                        "matched_product": "",
                        "store_name": "",
                        "address": "",
                        "status": "NO_MATCH",
                        "score": str(STATUS_SCORES["NO_MATCH"]),
                        "confidence": "high",
                        "details": details,
                        "url": TARGET_SEARCH_PAGE.format(query=quote_plus(product)),
                        "location_mode": "api",
                        "location_notes": "Using Target search and fulfillment APIs instead of DOM scraping.",
                        "zip_code": zip_code,
                        "radius_miles": "",
                        "run_at": run_at,
                    }
                )
                continue

            matched_title = html.unescape(
                best_product.get("item", {}).get("product_description", {}).get("title", "")
            )
            product_url = best_product.get("item", {}).get("enrichment", {}).get("buy_url", TARGET_SEARCH_PAGE.format(query=quote_plus(product)))
            tcin = str(best_product.get("tcin", ""))

            for store in stores:
                summary = _fetch_fulfillment(
                    api_key=api_key,
                    visitor_id=visitor_id,
                    product_tcin=tcin,
                    zip_code=zip_code,
                    store=store,
                )
                status, details, confidence, _quantity = _status_from_fulfillment(summary)
                results.append(
                    {
                        "retailer": "Target",
                        "product": product,
                        "matched_product": matched_title,
                        "store_name": store.name,
                        "address": store.address,
                        "status": status,
                        "score": str(STATUS_SCORES[status]),
                        "confidence": confidence,
                        "details": details,
                        "url": product_url,
                        "location_mode": "api",
                        "location_notes": "Using Target search and fulfillment APIs instead of DOM scraping.",
                        "zip_code": zip_code,
                        "radius_miles": "",
                        "run_at": run_at,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "retailer": "Target",
                    "product": product,
                    "matched_product": "",
                    "store_name": "",
                    "address": "",
                    "status": "ERROR",
                    "score": str(STATUS_SCORES["ERROR"]),
                    "confidence": "low",
                    "details": f"{type(exc).__name__}: {exc}",
                    "url": TARGET_SEARCH_PAGE.format(query=quote_plus(product)),
                    "location_mode": "api",
                    "location_notes": "Using Target search and fulfillment APIs instead of DOM scraping.",
                    "zip_code": zip_code,
                    "radius_miles": "",
                    "run_at": run_at,
                }
            )

    return results, store_rows
