import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import generate_snapshot
import target_api


class FulfillmentTests(unittest.TestCase):
    def test_missing_availability_is_not_out_of_stock(self):
        status, _, confidence, _ = target_api._status_from_fulfillment({})
        self.assertEqual((status, confidence), ("UNKNOWN", "low"))

    def test_known_unavailable_and_available_statuses(self):
        summary = {
            "fulfillment": {
                "store_options": [{
                    "order_pickup": {"availability_status": "OUT_OF_STOCK"},
                    "in_store_only": {"availability_status": "OUT_OF_STOCK"},
                }],
                "scheduled_delivery": {"availability_status": "OUT_OF_STOCK"},
            }
        }
        self.assertEqual(target_api._status_from_fulfillment(summary)[0], "OUT_OF_STOCK")
        summary["fulfillment"]["scheduled_delivery"]["availability_status"] = "IN_STOCK"
        self.assertEqual(target_api._status_from_fulfillment(summary)[0], "DELIVERY_ONLY")
        summary["fulfillment"]["store_options"][0]["order_pickup"]["availability_status"] = "UNKNOWN"
        self.assertEqual(target_api._status_from_fulfillment(summary)[0], "UNKNOWN")
        summary["fulfillment"]["store_options"][0]["order_pickup"]["availability_status"] = "IN_STOCK"
        summary["fulfillment"]["store_options"][0]["location_available_to_promise_quantity"] = 2
        self.assertEqual(target_api._status_from_fulfillment(summary)[0], "LIMITED_STOCK")


class SnapshotTests(unittest.TestCase):
    @patch.object(generate_snapshot.config, "ZIP_CODE", "12345")
    @patch.object(generate_snapshot.config, "PRODUCTS", ["Snack"])
    @patch.object(generate_snapshot.config, "STORE_LIMIT", 2)
    @patch.object(target_api, "check_inventory")
    def test_successful_snapshot_contains_only_public_fields(self, check_inventory):
        check_inventory.return_value = ([{
            "product": "Snack", "status": "IN_STOCK", "store_name": "Store",
            "distance": "0.7 mi", "pack_size": "12", "price": "$8.89",
            "url": "https://www.target.com/", "internal_field": "not published",
        }], [{"distance": "0.0 mi"}])
        snapshot = generate_snapshot.build_snapshot()
        self.assertEqual(snapshot["scan_status"], "complete")
        self.assertEqual(snapshot["zip_code"], "12345")
        self.assertEqual(snapshot["results"][0]["status"], "IN_STOCK")
        self.assertEqual(snapshot["results"][0]["price"], "$8.89")
        self.assertEqual(snapshot["results"][0]["distance"], "0.7 mi")
        self.assertEqual(snapshot["results"][0]["pack_size"], "12")
        self.assertNotIn("internal_field", snapshot["results"][0])
        check_inventory.assert_called_once_with(
            zip_code="12345", products=["Snack"], store_limit=2,
            radius_miles=generate_snapshot.config.RADIUS_MILES,
            origin=generate_snapshot.config.ZIP_COORDINATES,
            product_pack_sizes=generate_snapshot.config.PRODUCT_PACK_SIZES,
        )

    @patch.object(target_api, "check_inventory")
    def test_errors_are_visible_without_publishing_exception_details(self, check_inventory):
        check_inventory.return_value = ([{
            "product": "Snack", "status": "ERROR", "details": "private error detail",
        }], [])
        with contextlib.redirect_stderr(io.StringIO()) as output:
            snapshot = generate_snapshot.build_snapshot()
        self.assertEqual(snapshot["scan_status"], "partial")
        self.assertNotIn("private error detail", snapshot["results"][0]["details"])
        self.assertIn("private error detail", output.getvalue())

    @patch.object(target_api, "check_inventory", side_effect=RuntimeError("upstream failure"))
    def test_total_failure_produces_error_snapshot(self, check_inventory):
        with contextlib.redirect_stderr(io.StringIO()):
            snapshot = generate_snapshot.build_snapshot()
        self.assertEqual(snapshot["scan_status"], "error")
        self.assertEqual(snapshot["results"], [])
        check_inventory.assert_called_once()

    @patch.object(generate_snapshot.config, "ZIP_CODE", "invalid")
    @patch.object(target_api, "check_inventory")
    def test_invalid_configuration_does_not_contact_target(self, check_inventory):
        with contextlib.redirect_stderr(io.StringIO()):
            snapshot = generate_snapshot.build_snapshot()
        self.assertEqual(snapshot["scan_status"], "error")
        check_inventory.assert_not_called()

    def test_main_writes_a_snapshot_for_the_site(self):
        snapshot = {"scan_status": "complete", "results": []}
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(generate_snapshot, "build_snapshot", return_value=snapshot):
                with patch.object(generate_snapshot, "Path", return_value=Path(directory)):
                    generate_snapshot.main()
            generated = json.loads((Path(directory) / "data" / "inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(generated, snapshot)


if __name__ == "__main__":
    unittest.main()
