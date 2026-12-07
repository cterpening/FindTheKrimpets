from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import config
import target_api


def build_snapshot() -> dict:
    snapshot = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "zip_code": config.ZIP_CODE,
        "radius_miles": config.RADIUS_MILES,
        "products": config.PRODUCTS,
        "store_limit": config.STORE_LIMIT,
        "scan_status": "complete",
        "results": [],
    }

    try:
        if not re.fullmatch(r"\d{5}", config.ZIP_CODE):
            raise ValueError("ZIP_CODE must be a five-digit ZIP code.")
        if not config.PRODUCTS or any(not product.strip() for product in config.PRODUCTS):
            raise ValueError("PRODUCTS must contain at least one non-empty product.")
        if config.STORE_LIMIT < 1:
            raise ValueError("STORE_LIMIT must be positive.")
        results, _ = target_api.check_inventory(
            zip_code=config.ZIP_CODE,
            products=config.PRODUCTS,
            store_limit=config.STORE_LIMIT,
            radius_miles=config.RADIUS_MILES,
            origin=config.ZIP_COORDINATES,
            product_pack_sizes=config.PRODUCT_PACK_SIZES,
        )
        fields = (
            "retailer", "product", "matched_product", "store_name", "address", "distance", "pack_size",
            "price", "status", "confidence", "details", "url",
        )
        for result in results:
            row = {field: result.get(field, "") for field in fields}
            if row["status"] == "ERROR":
                row["details"] = "This product or store could not be checked. See the GitHub Actions run for details."
                print(f"Inventory check failed for {row['product']}: {result.get('details', '')}", file=sys.stderr)
            snapshot["results"].append(row)
        if not results or any(row["status"] == "ERROR" for row in snapshot["results"]):
            snapshot["scan_status"] = "partial" if results else "error"
    except Exception as exc:
        print(f"Inventory scan failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        snapshot["scan_status"] = "error"

    snapshot["generated_at"] = datetime.now(timezone.utc).isoformat()
    return snapshot


def main() -> None:
    snapshot = build_snapshot()
    destination = Path("site") / "data" / "inventory.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    if snapshot["scan_status"] != "complete":
        print("::warning::Inventory scan was incomplete. The published site will show the failure.")


if __name__ == "__main__":
    main()
