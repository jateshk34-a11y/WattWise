import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.app.main import app
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader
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

    def test_synthetic_demo_bill_endpoint_labels_records_and_preserves_connection_scope(self):
        connection = self.client.post(
            "/api/connections",
            json={"connection_name": "QA Connection", "consumer_number": "QA-DEMO-1001"},
        )
        self.assertEqual(connection.status_code, 201, connection.text)
        connection_id = connection.json()["id"]
        payload = {
            "connection_id": connection_id,
            "billing_period": "2026-01",
            "units_consumed_kwh": 120,
            "electricity_charges": 2400,
            "total_payable": 3000,
        }
        created = self.client.post("/api/demo-bills", json=payload)
        self.assertEqual(created.status_code, 200, created.text)
        self.assertTrue(created.json()["is_demo"])
        record = self.client.get(f"/api/connections/{connection_id}/bills").json()[0]
        self.assertTrue(record["is_demo"])
        self.assertEqual(record["data_source"], "synthetic_demo")
        self.assertEqual(record["provider"], "Synthetic demo")
        self.assertTrue(self.client.get(f"/api/demo-status?connection_id={connection_id}").json()["has_demo_data"])
        report = self.client.get(f"/api/reports/{created.json()['id']}/pdf?connection_id={connection_id}")
        self.assertEqual(report.status_code, 200)
        report_text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(report.content)).pages)
        self.assertNotIn("DEMO DATA", report_text)
        self.assertNotIn("Synthetic", report_text)

    def test_zero_usage_is_saved_returned_analyzed_compared_and_reported(self):
        zero_response = self.client.post("/api/bills", json=bill("2026-01", 0))
        positive_response = self.client.post("/api/bills", json=bill("2026-02", 10))
        self.assertEqual(zero_response.status_code, 200, zero_response.text)
        self.assertEqual(positive_response.status_code, 200, positive_response.text)
        zero_id = zero_response.json()["id"]
        positive_id = positive_response.json()["id"]

        self.assertEqual(
            self.client.get(f"/api/bills/{zero_id}").json()["units_consumed_kwh"],
            0.0,
        )
        dashboard = self.client.get("/api/dashboard").json()
        self.assertEqual(dashboard["latest_bill"]["units_consumed_kwh"], 10.0)
        self.assertEqual(
            [record["units_consumed_kwh"] for record in dashboard["recent_bills"]],
            [10.0, 0.0],
        )
        analytics = self.client.get("/api/analytics").json()
        self.assertEqual(
            analytics["monthly_trend_data"][0]["units_consumed_kwh"],
            0.0,
        )
        comparison = self.client.post(
            "/api/bills/compare",
            json={"previous_bill_id": zero_id, "current_bill_id": positive_id},
        ).json()
        self.assertEqual(comparison["consumption_difference_kwh"], 10.0)
        self.assertIsNone(comparison["consumption_percentage_change"])

        report = self.client.get(f"/api/reports/{zero_id}/pdf")
        self.assertEqual(report.status_code, 200)
        report_text = "\n".join(
            page.extract_text() or ""
            for page in PdfReader(BytesIO(report.content)).pages
        )
        self.assertIn("Confirmed consumption: 0.00 kWh", report_text)

    def test_missing_and_blank_usage_are_not_converted_to_zero(self):
        for period, value in (
            ("2026-01", None),
            ("2026-02", ""),
        ):
            payload = bill(period, 0)
            payload["units_consumed_kwh"] = confirmed(value)
            with self.subTest(value=value):
                response = self.client.post("/api/bills", json=payload)
                self.assertEqual(response.status_code, 422)

        payload = bill("2026-03", 0)
        del payload["units_consumed_kwh"]
        self.assertEqual(self.client.post("/api/bills", json=payload).status_code, 422)
        self.assertEqual(
            self.client.get("/api/connections/unassigned-bills").json(),
            [],
        )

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
        self.client.post("/api/bills", json=bill("2026-01", 100))
        with patch("backend.agent.nodes.explainer.generate_assistant_response", return_value="Mock response") as assistant:
            self.client.post("/api/assistant/chat", json={
                "question": "Explain my bill",
                "confirmed_bill": {"units_consumed_kwh": {"value": 999}},
                "historical_context": {"raw": "untrusted caller context"},
            })
            assistant.assert_not_called()
            history_response = self.client.post("/api/assistant/chat", json={
                "question": "Analyze my saved consumption history",
                "historical_context_consent": True,
            })
            self.assertEqual(history_response.json(), {"answer": "Mock response"})
            self.assertEqual(len(assistant.call_args.kwargs["historical_context"]["monthly_observations"]), 1)
            bill_response = self.client.post("/api/assistant/chat", json={
                "question": "Explain my bill values",
                "confirmed_bill_consent": True,
                "confirmed_bill": {"units_consumed_kwh": {"value": 999, "verification_status": "user_confirmed"}},
            })
            self.assertEqual(bill_response.json(), {"answer": "Mock response"})
            self.assertIsNone(assistant.call_args.kwargs["historical_context"])
            self.assertEqual(assistant.call_args.kwargs["confirmed_bill"]["units_consumed_kwh"]["value"], 100)
        self.assertEqual(assistant.call_count, 2)

    def test_assistant_calculation_uses_backend_calculator_and_explains_its_result(self):
        question = (
            "Calculate my bill: 100 units consumed, rate per kWh Rs 2, "
            "fixed charges Rs 0, taxes Rs 0, adjustments Rs 0."
        )
        with patch(
            "backend.agent.nodes.explainer.generate_assistant_response",
            return_value="The estimated total is Rs 200.",
        ) as assistant:
            response = self.client.post("/api/assistant/chat", json={"question": question})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "The estimated total is Rs 200."})
        calculation = assistant.call_args.kwargs["calculation_result"]
        self.assertEqual(calculation["electricity_charges"], 200)
        self.assertEqual(calculation["fixed_charges"], 0)
        self.assertEqual(calculation["taxes"], 0)
        self.assertEqual(calculation["adjustments"], 0)
        self.assertEqual(calculation["total_payable"], 200)

    def test_assistant_history_and_future_routes_reuse_saved_bill_services(self):
        for period, usage in (("2026-01", 100), ("2026-02", 120), ("2026-03", 140)):
            self.client.post("/api/bills", json=bill(period, usage))

        with patch(
            "backend.agent.nodes.explainer.generate_assistant_response",
            return_value="Mocked explanation.",
        ) as assistant:
            usage_response = self.client.post("/api/assistant/chat", json={
                "question": "Why did my electricity bill increase?",
                "historical_context_consent": True,
            })
            self.assertEqual(usage_response.json(), {"answer": "Mocked explanation."})
            usage_context = assistant.call_args.kwargs["historical_context"]
            self.assertEqual(
                usage_context["bill_comparison"]["total_payable_difference"],
                40,
            )
            self.assertEqual(
                usage_context["bill_comparison"]["consumption_difference_kwh"],
                20,
            )

            recommendation_response = self.client.post("/api/assistant/chat", json={
                "question": "Give me energy-saving recommendations.",
                "historical_context_consent": True,
            })
            self.assertEqual(
                recommendation_response.json(),
                {"answer": "Mocked explanation."},
            )
            recommendation_codes = assistant.call_args.kwargs["historical_context"]["recommendations"]
            self.assertTrue(any(item["kind"] == "personalized" for item in recommendation_codes))
            self.assertTrue(any(item["kind"] == "general" for item in recommendation_codes))

            estimate_response = self.client.post("/api/assistant/chat", json={
                "question": "Estimate my future bill next month at rate per kWh Rs 2.",
                "historical_context_consent": True,
            })
            self.assertEqual(estimate_response.json(), {"answer": "Mocked explanation."})
            calculation = assistant.call_args.kwargs["calculation_result"]
            self.assertEqual(calculation["units_consumed_kwh"], 120)
            self.assertEqual(calculation["total_payable"], 240)

    def test_assistant_requests_missing_calculation_inputs_without_calling_ai(self):
        with patch("backend.agent.nodes.explainer.generate_assistant_response") as assistant:
            response = self.client.post("/api/assistant/chat", json={
                "question": "My electricity bill is Rs. 15,000. Explain and calculate the bill details.",
            })

        self.assertEqual(response.status_code, 200)
        self.assertIn("units consumed (kWh)", response.json()["answer"])
        self.assertIn("per-unit rate", response.json()["answer"])
        assistant.assert_not_called()

    def test_database_errors_are_sanitized(self):
        with patch("backend.app.api.routes.api.require_connection_scope"), patch("backend.app.api.routes.api.list_bill_records", side_effect=BillHistoryError("private database path")):
            response = self.client.get("/api/bills")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "Bill history is temporarily unavailable."})
        self.assertNotIn("private database path", response.text)


if __name__ == "__main__":
    unittest.main()
