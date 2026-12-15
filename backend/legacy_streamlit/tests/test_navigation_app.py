import tempfile
import unittest
from pathlib import Path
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


class NavigationAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        database_path = Path(self.temporary_directory.name) / "history.sqlite3"
        database_patcher = patch(
            "backend.services.bill_history.DEFAULT_DATABASE_PATH",
            database_path,
        )
        database_patcher.start()
        self.addCleanup(database_patcher.stop)

    def test_only_requested_pages_and_combined_sections_are_available(self) -> None:
        for period, consumption in (
            ("2026-01", 100),
            ("2026-02", 120),
            ("2026-03", 140),
        ):
            save_confirmed_bill(_confirmed_bill(period, consumption))

        app = open_page("dashboard")
        self.assertFalse(app.exception, app.exception)
        nav_keys = [
            widget.key
            for widget in app.button
            if widget.key and widget.key.startswith("wattwise-nav-")
        ]
        self.assertEqual(
            set(nav_keys),
            {
                "wattwise-nav-dashboard-active",
                "wattwise-nav-bill-management",
                "wattwise-nav-insights",
                "wattwise-nav-pdf-reports",
            },
        )
        self.assertTrue(app.get_by_key("open_assistant_panel"))
        self.assertNotIn("bill_upload", [widget.key for widget in app.file_uploader])
        self.assertNotIn("calc_units", [widget.key for widget in app.number_input])
        self.assertEqual(len(app.echarts_chart), 1)

        app.get_by_key("wattwise-nav-bill-management").click().run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.title[0].value, "Bill Management")
        self.assertTrue(app.get_by_key("wattwise-nav-bill-management-active"))
        for key in (
            "bill_upload",
            "calc_units",
            "save_confirmed_bill_history",
            "bill_comparison_current",
        ):
            self.assertTrue(app.get_by_key(key), key)
        self.assertTrue(app.get_by_key("open_assistant_panel"))

        app.get_by_key("wattwise-nav-insights").click().run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.title[0].value, "Insights")
        self.assertTrue(app.get_by_key("wattwise-nav-insights-active"))
        self.assertTrue(app.get_by_key("future_bill_rate"))
        self.assertEqual(len(app.echarts_chart), 5)
        self.assertIn(
            "General suggestions",
            [item.value for item in app.subheader],
        )
        self.assertTrue(app.get_by_key("open_assistant_panel"))

        app.get_by_key("wattwise-nav-pdf-reports").click().run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertTrue(app.get_by_key("wattwise-nav-pdf-reports-active"))
        self.assertTrue(app.get_by_key("generate_pdf_report"))
        self.assertTrue(app.get_by_key("open_assistant_panel"))


if __name__ == "__main__":
    unittest.main()
