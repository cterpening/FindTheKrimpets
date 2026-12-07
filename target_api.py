from __future__ import annotations

import html
import json
import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.error import HTTPError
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
    "strawberry": {"strawberry", "strawberries"},
}

FLAVOR_TOKENS = {
    "vanilla": {"vanilla"},
    "cherry": {"cherry", "cherries"},
    "float": {"float"},
    "strawberry": {"strawberry", "strawberries"},
    "blackberry": {"blackberry", "blackberries"},
    "cream": {"cream"},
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
    del title_text
    synonyms = TARGET_TOKEN_SYNONYMS.get(token, {token})
    return any(synonym in title_tokens for synonym in synonyms)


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


def _flavors_in_text(value: str) -> set[str]:
    tokens = set(_normalize_text(value).split())
    return {flavor for flavor, words in FLAVOR_TOKENS.items() if tokens.intersection(words)}


def _pick_pack_products(query: str, products: Sequence[dict], allowed_sizes: Sequence[int]) -> Dict[int, dict]:
    query_flavors = _flavors_in_text(query)
    query_tokens = set(_significant_tokens(query))
    matches: Dict[int, Tuple[float, dict]] = {}
    for product in products:
        title = html.unescape(product.get("item", {}).get("product_description", {}).get("title", ""))
        match = re.search(r"\b(\d+)\s*[- ]?\s*(?:pk|packs?|ct|count|cans?|bottles?)\b", title, re.IGNORECASE)
        if not match or int(match.group(1)) not in allowed_sizes or not product.get("tcin"):
            continue
        coverage, ratio = _candidate_score(query, title)
        if coverage < 1.0:
            continue
        title_tokens = set(_normalize_text(title).split())
        if "coke" in query_tokens and "coke" not in title_tokens and not {"coca", "cola"} <= title_tokens:
            continue
        title_flavors = _flavors_in_text(title)
        if "strawberry" in query_flavors:
            title_flavors.discard("cream")
        if title_flavors - query_flavors:
            continue
        size = int(match.group(1))
        if size not in matches or ratio > matches[size][0]:
            matches[size] = (ratio, product)
    return {size: match[1] for size, match in matches.items()}


def _format_address(address: dict) -> str:
    parts = [
        address.get("address_line1", "").strip(),
        address.get("city", "").strip(),
        address.get("region", "").strip(),
        address.get("postal_code", "").strip(),
    ]
    return ", ".join(part for part in parts if part)


def _distance_in_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_miles = 3958.8
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return radius_miles * c


def _distance_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    return f"{_distance_in_miles(lat1, lon1, lat2, lon2):.1f} mi"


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
    summary = summaries[0]
    if str(summary.get("tcin", "")) != product_tcin:
        raise ValueError(f"Fulfillment payload did not match TCIN {product_tcin}.")
    return summary


def _status_from_fulfillment(summary: dict, store_id: Optional[str] = None) -> Tuple[str, str, str, float]:
    fulfillment = summary.get("fulfillment", {})
    store_options = fulfillment.get("store_options", [])
    if store_id is None:
        store_option = store_options[0] if store_options else {}
    else:
        store_option = next((option for option in store_options if str(option.get("location_id")) == store_id), {})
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


def _price_for_store(summary: dict, store_id: str) -> str:
    price = summary.get("price") or {}
    amount = price.get("current_retail")
    if str(price.get("location_id", "")) != store_id:
        return ""
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount) or amount < 0:
        return ""
    return f"${amount:,.2f}"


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


def check_inventory(
    zip_code: str,
    products: Iterable[str],
    store_limit: int = 5,
    *,
    radius_miles: Optional[float] = None,
    origin: Optional[Tuple[float, float]] = None,
    product_pack_sizes: Optional[Mapping[str, Sequence[int]]] = None,
) -> Tuple[List[Dict[str, str]], List[dict]]:
    products = list(products)
    if not products:
        return [], []
    if radius_miles is not None:
        if origin is None or not math.isfinite(radius_miles) or radius_miles <= 0:
            raise ValueError("A positive radius and ZIP coordinates are required.")
        if not (-90 <= origin[0] <= 90 and -180 <= origin[1] <= 180):
            raise ValueError("ZIP coordinates are invalid.")

    page_html = _fetch_text(TARGET_SEARCH_PAGE.format(query=quote_plus(products[0])))
    api_key = _extract_api_key(page_html)
    visitor_id = uuid.uuid4().hex.upper()
    stores = _preferred_stores(api_key=api_key, zip_code=zip_code, limit=store_limit, visitor_id=visitor_id)
    run_at = datetime.now(timezone.utc).isoformat()

    if radius_miles is not None and origin is not None:
        stores = [
            store for store in stores
            if (store.latitude or store.longitude)
            and -90 <= store.latitude <= 90
            and -180 <= store.longitude <= 180
            and _distance_in_miles(origin[0], origin[1], store.latitude, store.longitude) <= radius_miles
        ]

    radius_text = str(radius_miles) if radius_miles is not None else ""
    distance_origin = origin if origin is not None else (
        (stores[0].latitude, stores[0].longitude) if stores else None
    )

    def store_distance(store: TargetStore) -> str:
        if distance_origin and (store.latitude or store.longitude) and any(distance_origin):
            return _distance_miles(distance_origin[0], distance_origin[1], store.latitude, store.longitude)
        return ""

    def result_row(
        product: str,
        status: str,
        details: str,
        *,
        store: Optional[TargetStore] = None,
        matched_product: str = "",
        pack_size: Optional[int] = None,
        price: str = "",
        confidence: str = "low",
        url: str = "",
    ) -> Dict[str, str]:
        return {
            "retailer": "Target",
            "product": product,
            "matched_product": matched_product,
            "store_name": store.name if store else "",
            "address": store.address if store else "",
            "distance": store_distance(store) if store else "",
            "pack_size": str(pack_size) if pack_size is not None else "",
            "price": price,
            "status": status,
            "score": str(STATUS_SCORES[status]),
            "confidence": confidence,
            "details": details,
            "url": url or TARGET_SEARCH_PAGE.format(query=quote_plus(product)),
            "location_mode": "api",
            "location_notes": "Using Target search and fulfillment APIs.",
            "zip_code": zip_code,
            "radius_miles": radius_text,
            "run_at": run_at,
        }

    if not stores:
        details = "Target did not return any verifiable preferred stores for this search area."
        return [result_row(product, "ERROR", details) for product in products], []

    primary_store = stores[0]
    store_rows = [
        {
            "retailer": "Target",
            "store_name": store.name,
            "address": store.address,
            "distance": store_distance(store),
            "store_url": store.store_url,
            "details": "Nearby Target store from Target preferred stores lookup.",
            "zip_code": zip_code,
            "radius_miles": radius_text,
            "run_at": run_at,
        }
        for store in stores
    ]

    results: List[Dict[str, str]] = []
    for product_index, product in enumerate(products):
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
            sizes = product_pack_sizes.get(product, ()) if product_pack_sizes else ()
            if sizes:
                pack_matches = _pick_pack_products(product, search_results, sizes)
                selections = [(size, pack_matches.get(size)) for size in sizes]
            else:
                selections = [(None, best_product)]

            for pack_size, matched in selections:
                if pack_size is not None and not matched:
                    pack_results = _search_products(
                        api_key=api_key,
                        visitor_id=visitor_id,
                        query=f"{product} {pack_size} pack",
                        zip_code=zip_code,
                        primary_store=primary_store,
                        stores=stores,
                    )
                    matched = _pick_pack_products(product, pack_results, (pack_size,)).get(pack_size)
                    _, near_matches = _pick_best_product(product, pack_results)
                if not matched:
                    size_text = f" {pack_size}-pack" if pack_size is not None else ""
                    details = f"No matching{size_text} product appeared in Target's search results."
                    if near_matches:
                        details += f" Closest matches: {', '.join(near_matches)}."
                    results.append(result_row(product, "NO_MATCH", details, pack_size=pack_size, confidence="high"))
                    continue

                matched_title = html.unescape(matched.get("item", {}).get("product_description", {}).get("title", ""))
                product_url = matched.get("item", {}).get("enrichment", {}).get("buy_url") or ""
                tcin = str(matched.get("tcin", ""))
                if not tcin:
                    raise ValueError("The matched Target product has no product ID.")

                for store in stores:
                    try:
                        summary = _fetch_fulfillment(
                            api_key=api_key,
                            visitor_id=visitor_id,
                            product_tcin=tcin,
                            zip_code=zip_code,
                            store=store,
                        )
                        status, details, confidence, _ = _status_from_fulfillment(summary, store.store_id)
                        results.append(result_row(
                            product, status, details, store=store, matched_product=matched_title,
                            pack_size=pack_size, price=_price_for_store(summary, store.store_id),
                            confidence=confidence, url=product_url,
                        ))
                    except HTTPError as exc:
                        if exc.code in {401, 403, 429, 435}:
                            raise
                        results.append(result_row(
                            product, "ERROR", f"{type(exc).__name__}: {exc}", store=store,
                            matched_product=matched_title, pack_size=pack_size, url=product_url,
                        ))
                    except Exception as exc:  # noqa: BLE001 - report the affected store
                        results.append(result_row(
                            product, "ERROR", f"{type(exc).__name__}: {exc}", store=store,
                            matched_product=matched_title, pack_size=pack_size, url=product_url,
                        ))
        except HTTPError as exc:
            results.append(result_row(product, "ERROR", f"{type(exc).__name__}: {exc}"))
            if exc.code in {401, 403, 429, 435}:
                for pending in products[product_index + 1:]:
                    results.append(result_row(pending, "ERROR", "Scan stopped after Target rejected a request."))
                break
        except Exception as exc:  # noqa: BLE001
            results.append(result_row(product, "ERROR", f"{type(exc).__name__}: {exc}"))

    return results, store_rows
