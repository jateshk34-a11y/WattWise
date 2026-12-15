import unittest
from unittest.mock import patch

from backend.app.main import app
from fastapi.testclient import TestClient


class APITests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    @patch("backend.app.api.routes.api.records", return_value=[])
    def test_health_and_empty_dashboard(self, _):
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok"})
        with patch("backend.app.api.routes.api.list_connections", return_value=[]):
            dashboard = self.client.get("/api/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.json()["total_saved_bills"], 0)
        self.assertIsNone(dashboard.json()["latest_bill"])

    def test_calculator_uses_original_rules(self):
        response = self.client.post("/api/bills/calculate", json={
            "units_consumed_kwh": 12.5, "per_unit_rate": 2.1,
            "fixed_charges": 10, "taxes": 0, "adjustments": -1,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total_payable"], 35.25)

    def test_calculator_rejects_negative_usage(self):
        response = self.client.post("/api/bills/calculate", json={
            "units_consumed_kwh": -1, "per_unit_rate": 1,
            "fixed_charges": 0, "taxes": 0, "adjustments": 0,
        })
        self.assertEqual(response.status_code, 422)

    def test_delete_requires_explicit_confirmation(self):
        response = self.client.delete("/api/bills/4")
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
