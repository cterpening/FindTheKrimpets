import math
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import target_api


def product(tcin, title):
    return {
        "tcin": tcin,
        "item": {
            "product_description": {"title": title},
            "enrichment": {"buy_url": "https://www.target.com/p/example"},
        },
    }


def store(store_id, latitude, longitude):
    return target_api.TargetStore(
        store_id=store_id,
        name=f"Store {store_id}",
        address="123 Main St",
        city="Fishers",
        state="IN",
        postal_code="46038",
        latitude=latitude,
        longitude=longitude,
    )


def summary(store_id, price):
    return {
        "price": {"location_id": int(store_id), "current_retail": price},
        "fulfillment": {
            "store_options": [{
                "location_id": store_id,
                "order_pickup": {"availability_status": "IN_STOCK"},
                "in_store_only": {"availability_status": "IN_STOCK"},
                "location_available_to_promise_quantity": 5,
            }]
        },
    }


class ProductMatchTests(unittest.TestCase):
    def test_selects_both_requested_pack_sizes_without_other_flavors(self):
        products = [
            product("1", "Coca-Cola Zero Sugar Cherry Float Soda - 12pk/12 fl oz Cans"),
            product("2", "Coca-Cola Cherry Zero Soda - 12pk/12 fl oz Cans"),
            product("3", "Coca-Cola Cherry Zero Soda - 24pk/12 fl oz Cans"),
            product("4", "Coca-Cola Cherry Soda - 12pk/12 fl oz Cans"),
            product("5", "Coca-Cola Cherry Zero Soda - 12 fl oz Can"),
            product("6", "Pepsi Zero Sugar Cherry Cola - 12pk/12 fl oz Cans"),
        ]
        matches = target_api._pick_pack_products("Cherry Coke Zero", products, (12, 24))
        self.assertEqual({size: row["tcin"] for size, row in matches.items()}, {12: "2", 24: "3"})

    def test_strawberries_and_cream_matches_strawberry_but_not_plain_dr_pepper(self):
        products = [
            product("1", "Dr Pepper Strawberries & Cream Zero Soda - 12pk/12 fl oz Cans"),
            product("2", "Dr Pepper Zero Sugar Soda - 12pk/12 fl oz Cans"),
        ]
        strawberry = target_api._pick_pack_products("Dr Pepper Strawberry Zero", products, (12, 24))
        plain = target_api._pick_pack_products("Dr Pepper Zero", products[:1], (12, 24))
        self.assertEqual(strawberry[12]["tcin"], "1")
        self.assertEqual(plain, {})


class LocationAndPriceTests(unittest.TestCase):
    def test_price_requires_matching_store_and_valid_amount(self):
        self.assertEqual(target_api._price_for_store(summary("1", 8.89), "1"), "$8.89")
        self.assertEqual(target_api._price_for_store(summary("1", 8.89), "2"), "")
        self.assertEqual(target_api._price_for_store(summary("1", -1), "1"), "")

    def test_fulfillment_does_not_use_another_store(self):
        status, _, confidence, _ = target_api._status_from_fulfillment(summary("1", 8.89), "2")
        self.assertEqual((status, confidence), ("UNKNOWN", "low"))

    @patch.object(target_api, "_fetch_json", new=lambda _: {"data": {"product_summaries": [{"tcin": "other"}]}})
    def test_fulfillment_rejects_another_product(self):
        with self.assertRaisesRegex(ValueError, "did not match"):
            target_api._fetch_fulfillment("key", "visitor", "123", "46038", store("1", 39.9575, -86.023))

    @patch.object(target_api, "_fetch_text", new=lambda _: "page")
    @patch.object(target_api, "_extract_api_key", new=lambda _: "key")
    @patch.object(target_api, "_preferred_stores")
    @patch.object(target_api, "_search_products")
    @patch.object(target_api, "_fetch_fulfillment")
    def test_only_stores_inside_unrounded_radius_get_prices(self, fulfillment, search, preferred):
        origin = (39.9575, -86.023)
        delta = lambda miles: math.degrees(miles / 3958.8)
        inside = store("1", origin[0] + delta(9.999), origin[1])
        outside = store("2", origin[0] + delta(10.001), origin[1])
        preferred.return_value = [inside, outside, store("3", 0.0, 0.0)]
        search.return_value = [product("123", "Coca-Cola Cherry Zero Soda - 12pk/12 fl oz Cans")]
        fulfillment.return_value = summary("1", 8.89)

        rows, stores = target_api.check_inventory(
            "46038", ["Cherry Coke Zero"], radius_miles=10, origin=origin,
            product_pack_sizes={"Cherry Coke Zero": (12, 24)},
        )

        self.assertEqual([row["store_name"] for row in stores], ["Store 1"])
        self.assertEqual(fulfillment.call_count, 1)
        self.assertEqual(rows[0]["price"], "$8.89")
        self.assertEqual(rows[0]["pack_size"], "12")
        self.assertEqual((rows[1]["status"], rows[1]["pack_size"]), ("NO_MATCH", "24"))
        self.assertEqual(search.call_args_list[-1].kwargs["query"], "Cherry Coke Zero 24 pack")

    @patch.object(target_api, "_fetch_text", new=lambda _: "page")
    @patch.object(target_api, "_extract_api_key", new=lambda _: "key")
    @patch.object(target_api, "_preferred_stores")
    @patch.object(target_api, "_search_products")
    @patch.object(target_api, "_fetch_fulfillment")
    def test_missing_pack_is_searched_separately(self, fulfillment, search, preferred):
        preferred.return_value = [store("1", 39.9575, -86.023)]
        search.side_effect = [
            [product("12", "Coca-Cola Cherry Zero Soda - 12pk/12 fl oz Cans")],
            [product("24", "Coca-Cola Cherry Zero Soda - 24pk/12 fl oz Cans")],
        ]
        fulfillment.return_value = summary("1", 8.89)
        rows, _ = target_api.check_inventory(
            "46038", ["Cherry Coke Zero"], radius_miles=10, origin=(39.9575, -86.023),
            product_pack_sizes={"Cherry Coke Zero": (12, 24)},
        )
        self.assertEqual([row["pack_size"] for row in rows], ["12", "24"])
        self.assertEqual(search.call_args_list[-1].kwargs["query"], "Cherry Coke Zero 24 pack")

    @patch.object(target_api, "_fetch_text", new=lambda _: "page")
    @patch.object(target_api, "_extract_api_key", new=lambda _: "key")
    @patch.object(target_api, "_preferred_stores")
    @patch.object(target_api, "_search_products")
    def test_target_rejection_stops_further_requests(self, search, preferred):
        preferred.return_value = [store("1", 39.9575, -86.023)]
        search.side_effect = HTTPError("https://example.test", 435, "blocked", None, None)
        rows, _ = target_api.check_inventory(
            "46038", ["First", "Second"], radius_miles=10, origin=(39.9575, -86.023),
        )
        self.assertEqual(search.call_count, 1)
        self.assertEqual([row["status"] for row in rows], ["ERROR", "ERROR"])


if __name__ == "__main__":
    unittest.main()
