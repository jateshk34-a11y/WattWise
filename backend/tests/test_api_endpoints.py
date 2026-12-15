import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from backend.app.main import app
from fastapi.testclient import TestClient
from PIL import Image
from backend.services.bill_history import BillHistoryError


def confirmed(value):
    return {"value": value, "verification_status": "user_confirmed"}


def bill(period, usage, connection_id=None):
    return {
        "provider": confirmed("QA Utility"),
        "billing_month": confirmed(period),
        "units_consumed_kwh": confirmed(usage),
        "electricity_charges": confirmed(usage * 2),
        "fixed_charges": confirmed(3),
        "taxes": confirmed(1),
        "adjustments": confirmed(0),
        "total_payable": confirmed(usage * 2 + 4),
        "connection_id": connection_id,
    }


class APIEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="wattwise-api-test-")
        self.database = Path(self.temp.name) / "history.sqlite3"
        self.database_patch = patch("backend.app.api.routes.api.DATABASE_PATH", self.database)
        self.database_patch.start()
        app.state.assistant_checkpointer = object()
        self.client = TestClient(app)

    def tearDown(self):
        self.database_patch.stop()
        self.temp.cleanup()

    def test_reader_file_validation_and_extraction_response(self):
        invalid = self.client.post("/api/bills/read", files={"file": ("bill.txt", b"plain text", "text/plain")})
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("Unsupported file type", invalid.json()["detail"])
        oversized = self.client.post("/api/bills/read", files={"file": ("bill.pdf", b"%PDF-" + b"x" * (10 * 1024 * 1024 + 1), "application/pdf")})
        self.assertEqual(oversized.status_code, 413)
        with patch("backend.app.api.routes.api.extract_bill_data", return_value={"file_type": "pdf", "fields": {}}) as extract:
            response = self.client.post("/api/bills/read", files={"file": ("bill.pdf", b"%PDF-1.4", "application/pdf")})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["file_type"], "pdf")
        extract.assert_called_once()
        for filename, image_format, mime in [
            ("bill.png", "PNG", "image/png"),
            ("bill.jpg", "JPEG", "image/jpeg"),
            ("bill.jpeg", "JPEG", "image/jpeg"),
        ]:
            image_bytes = BytesIO()
            Image.new("RGB", (12, 12), "white").save(image_bytes, format=image_format)
            with patch("backend.app.api.routes.api.extract_bill_data", return_value={"file_type": "image", "fields": {}}):
                image_result = self.client.post("/api/bills/read", files={"file": (filename, image_bytes.getvalue(), mime)})
            self.assertEqual(image_result.status_code, 200, filename)
        mismatch = self.client.post("/api/bills/read", files={"file": ("bill.png", b"%PDF-1.4", "image/png")})
        self.assertEqual(mismatch.status_code, 400)

    def test_bill_history_detail_filter_duplicate_and_delete(self):
        response = self.client.post("/api/bills", json=bill("2026-01", 100))
        self.assertEqual(response.status_code, 200)
        bill_id = response.json()["id"]
        self.assertEqual(self.client.get(f"/api/bills/{bill_id}").json()["billing_period"], "2026-01")
        self.assertEqual(len(self.client.get("/api/bills?year=2026&search=QA").json()), 1)
        self.assertEqual(self.client.get("/api/bills?year=20x6").status_code, 422)
        self.assertEqual(self.client.post("/api/bills", json=bill("2026-01", 999)).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/bills/{bill_id}").status_code, 400)
        self.assertEqual(self.client.delete(f"/api/bills/{bill_id}?confirm=true").json(), {"deleted": True})
        self.assertEqual(self.client.get(f"/api/bills/{bill_id}").status_code, 404)

    def test_connections_and_all_bill_features_are_isolated_by_connection(self):
        home = self.client.post("/api/connections", json={
            "connection_name": "Home", "consumer_number": "12-345678",
            "account_number": "ACCOUNT-H", "contract_number": "CONTRACT-H",
            "identifiers": [{"identifier_type":"Reference Number", "identifier_value":"LESCO-REF-48291", "provider":"LESCO"}],
        })
        shop = self.client.post("/api/connections", json={
            "connection_name": "Shop", "consumer_number": "987654321",
        })
        self.assertEqual(home.status_code, 201, home.text)
        self.assertEqual(shop.status_code, 201, shop.text)
        home_id, shop_id = home.json()["id"], shop.json()["id"]
        self.assertEqual(self.client.get("/api/connections/match", params={"consumer_number":"12345678"}).json()["connection"]["id"], home_id)
        typed_match = self.client.get("/api/connections/match", params={
            "identifier_type":"Reference Number", "identifier_value":"LESCO REF 48291", "provider":"LESCO",
        }).json()["connection"]
        self.assertEqual(typed_match["id"], home_id)
        self.assertEqual(typed_match["match_confidence"], "exact_identifier")
        self.assertEqual(next(item for item in home.json()["identifiers"] if item["identifier_type"] == "Reference Number")["identifier_value"], "LESCO-REF-48291")
        duplicate_connection = self.client.post("/api/connections", json={"connection_name":"Copy", "consumer_number":"123 45678"})
        self.assertEqual(duplicate_connection.status_code, 409)

        home_ids, shop_ids = [], []
        for period, value in (("2025-01", 100), ("2025-02", 120), ("2025-03", 140)):
            home_ids.append(self.client.post("/api/bills", json=bill(period, value, home_id)).json()["id"])
            shop_ids.append(self.client.post("/api/bills", json=bill(period, value + 400, shop_id)).json()["id"])
        duplicate_bill = self.client.post("/api/bills", json=bill("2025-03", 999, home_id))
        self.assertEqual(duplicate_bill.status_code, 409)
        self.assertEqual(len(self.client.get(f"/api/connections/{home_id}/bills").json()), 3)
        self.assertEqual(self.client.get("/api/analytics", params={"connection_id":home_id}).json()["average_monthly_consumption_kwh"], 120)
        self.assertEqual(self.client.get("/api/analytics", params={"connection_id":shop_id}).json()["average_monthly_consumption_kwh"], 520)
        self.assertEqual(self.client.post("/api/predictions/consumption", params={"connection_id":home_id}).json()["predicted_consumption_kwh"], 120)
        self.assertEqual(self.client.post("/api/predictions/consumption", params={"connection_id":shop_id}).json()["predicted_consumption_kwh"], 520)
        self.assertEqual(self.client.get("/api/recommendations", params={"connection_id":home_id}).status_code, 200)
        cross_compare = self.client.post("/api/bills/compare", json={"previous_bill_id":home_ids[0], "current_bill_id":shop_ids[1], "connection_id":home_id})
        self.assertEqual(cross_compare.status_code, 422)
        report = self.client.get(f"/api/reports/{home_ids[-1]}/pdf", params={"connection_id":home_id})
        self.assertEqual(report.status_code, 200)
        changed = self.client.patch(f"/api/connections/{home_id}", json={"connection_name":"Main home"})
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["connection_name"], "Main home")

    def test_legacy_bills_remain_unassigned_until_confirmed_assignment(self):
        bill_id = self.client.post("/api/bills", json=bill("2026-01", 44)).json()["id"]
        self.assertEqual(self.client.get("/api/connections/unassigned-bills").json()[0]["id"], bill_id)
        connection = self.client.post("/api/connections", json={"connection_name":"Home", "consumer_number":"123456"}).json()
        assigned = self.client.post(f"/api/bills/{bill_id}/connection", json={"connection_id":connection["id"]})
        self.assertEqual(assigned.status_code, 200)
        self.assertEqual(self.client.get("/api/connections/unassigned-bills").json(), [])
        self.assertEqual(len(self.client.get(f"/api/connections/{connection['id']}/bills").json()), 1)

    def test_connection_can_use_reference_identifier_without_consumer_number(self):
        response = self.client.post("/api/connections", json={
            "connection_name":"Rental flat", "identifiers":[
                {"identifier_type":"Reference Number", "identifier_value":"REF-7654321", "provider":"MEPCO"}
            ],
        })
        self.assertEqual(response.status_code, 201, response.text)
        connection = response.json()
        self.assertEqual(connection["primary_identifier_type"], "Reference Number")
        matched = self.client.get("/api/connections/match", params={
            "identifier_type":"Reference Number", "identifier_value":"REF7654321", "provider":"MEPCO",
        })
        self.assertEqual(matched.json()["connection"]["id"], connection["id"])

    def test_analytics_recommendations_comparison_prediction_estimate_and_pdf(self):
        ids = []
        for period, usage in [("2026-01", 100), ("2026-02", 150), ("2026-03", 200)]:
            ids.append(self.client.post("/api/bills", json=bill(period, usage)).json()["id"])
        analytics = self.client.get("/api/analytics").json()
        self.assertEqual(analytics["months_with_consumption"], 3)
        self.assertEqual(len(analytics["bill_amount_trend_data"]), 3)
        self.assertIn("general_suggestions", self.client.get("/api/recommendations").json())
        comparison = self.client.post("/api/bills/compare", json={"previous_bill_id": ids[0], "current_bill_id": ids[2]})
        self.assertEqual(comparison.status_code, 200)
        self.assertEqual(comparison.json()["consumption_difference_kwh"], 100)
        self.assertEqual(self.client.post("/api/bills/compare", json={"previous_bill_id": 500, "current_bill_id": ids[0]}).status_code, 404)
        prediction = self.client.post("/api/predictions/consumption")
        self.assertEqual(prediction.json()["predicted_consumption_kwh"], 150)
        estimate = self.client.post("/api/bills/estimate", json={"per_unit_rate": 2, "fixed_charges": 5})
        self.assertEqual(estimate.status_code, 200)
        self.assertEqual(estimate.json()["estimate"]["total_payable"], 305)
        self.assertEqual(self.client.post("/api/bills/estimate", json={"per_unit_rate": -1}).status_code, 422)
        report = self.client.get(f"/api/reports/{ids[-1]}/pdf")
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.headers["content-type"], "application/pdf")
        self.assertTrue(report.content.startswith(b"%PDF"))
        self.assertEqual(self.client.get("/api/reports/999/pdf").status_code, 404)

    def test_assistant_privacy_consent_and_mocked_completion(self):
        mocked_result = {
            "answer": "Mock response", "selected_agent": "bill_analysis",
            "executed_tools": ["get_latest_confirmed_bill"],
            "workflow_status": "completed", "thread_id": "9b28d482-bc0a-4bbf-a0e5-4f5cbe567192", "error": None,
        }
        with patch("backend.app.api.routes.api.execute_assistant_request", return_value=mocked_result) as assistant:
            response = self.client.post("/api/assistant/chat", json={
                "question": "Explain my bill", "confirmed_bill": {"units_consumed_kwh": {"value": 100}},
                "historical_context": {"raw": "untrusted caller context"},
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["answer"], "Mock response")
            self.assertEqual(response.json()["selected_agent"], "bill_analysis")
            self.assertEqual(response.json()["executed_tools"], ["get_latest_confirmed_bill"])
            self.assertIsNone(assistant.call_args.kwargs["confirmed_bill"])
            self.assertFalse(assistant.call_args.kwargs["bill_consent"])
            history_response = self.client.post("/api/assistant/chat", json={
                "question": "Explain values", "confirmed_bill_consent": True,
                "confirmed_bill": {
                    "units_consumed_kwh": {"value": 100, "verification_status": "user_confirmed"},
                    "consumer_number": {"value": "SHOULD NEVER PASS", "verification_status": "user_confirmed"},
                    "raw_ocr": "SHOULD NEVER PASS",
                },
            })
            self.assertEqual(history_response.json()["workflow_status"], "completed")
            safe_bill = assistant.call_args.kwargs["confirmed_bill"]
            self.assertIn("units_consumed_kwh", safe_bill)
            self.assertNotIn("consumer_number", safe_bill)
            self.assertNotIn("raw_ocr", safe_bill)
            self.assertTrue(assistant.call_args.kwargs["bill_consent"])
            self.assertIsInstance(assistant.call_args.kwargs["thread_id"], str)
        self.assertEqual(assistant.call_count, 2)

    def test_assistant_rejects_blank_questions_and_non_v4_thread_ids(self):
        self.assertEqual(self.client.post("/api/assistant/chat", json={"question": "  "}).status_code, 422)
        self.assertEqual(self.client.post("/api/assistant/chat", json={
            "question": "hello", "thread_id": "00000000-0000-0000-0000-000000000001",
        }).status_code, 422)

    def test_assistant_thread_clear_requires_v4_uuid(self):
        response = self.client.delete("/api/assistant/threads/00000000-0000-0000-0000-000000000001")
        self.assertEqual(response.status_code, 422)

    def test_assistant_thread_clear_removes_only_requested_thread(self):
        checkpointer = Mock()
        app.state.assistant_checkpointer = checkpointer
        thread_id = "9b28d482-bc0a-4bbf-a0e5-4f5cbe567192"
        response = self.client.delete(f"/api/assistant/threads/{thread_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "cleared", "thread_id": thread_id})
        checkpointer.delete_thread.assert_called_once_with(thread_id)

    def test_database_errors_are_sanitized(self):
        with patch("backend.app.api.routes.api.require_connection_scope"), patch("backend.app.api.routes.api.list_bill_records", side_effect=BillHistoryError("private database path")):
            response = self.client.get("/api/bills")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "Bill history is temporarily unavailable."})
        self.assertNotIn("private database path", response.text)


if __name__ == "__main__":
    unittest.main()


