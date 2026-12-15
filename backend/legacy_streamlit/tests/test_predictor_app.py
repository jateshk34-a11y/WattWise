from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app_test_utils import open_page
from backend.services.bill_history import save_confirmed_bill


def _confirmed_bill(period: str, consumption: float) -> dict[str, object]:
    return {
        "billing_month": {
            "value": period,
            "verification_status": "user_confirmed",
        },
        "units_consumed_kwh": {
            "value": consumption,
            "verification_status": "user_confirmed",
        },
    }


class ConsumptionPredictionAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.database_path = Path(self.temporary_directory.name) / "history.sqlite3"
        database_patcher = patch(
            "backend.services.bill_history.DEFAULT_DATABASE_PATH",
            self.database_path,
        )
        database_patcher.start()
        self.addCleanup(database_patcher.stop)

    def test_app_waits_for_three_consecutive_records_then_shows_estimate(self) -> None:
        app = open_page("prediction")
        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any("Save 3 more records" in item.value for item in app.info)
        )
        self.assertFalse(
            any(
                "Estimated next-month electricity consumption" in item.label
                for item in app.metric
            )
        )

        save_confirmed_bill(_confirmed_bill("2026-01", 100))
        save_confirmed_bill(_confirmed_bill("2026-02", 200))
        app.run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any("Save 1 more record" in item.value for item in app.info)
        )

        save_confirmed_bill(_confirmed_bill("2026-03", 300))
        app.run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any(
                "Estimated next-month electricity consumption" in item.label
                and item.value == "200.00 kWh"
                for item in app.metric
            )
        )
        self.assertTrue(
            any("Estimated billing period: 2026-04" in item.value for item in app.caption)
        )
        self.assertTrue(
            any("three most recent consecutive" in item.value.lower() for item in app.caption)
        )
        self.assertTrue(
            any("not a guaranteed result" in item.value for item in app.warning)
        )
        self.assertEqual(len(app.echarts_chart), 5)


if __name__ == "__main__":
    unittest.main()
