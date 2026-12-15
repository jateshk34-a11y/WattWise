from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app_test_utils import open_page
from backend.services.bill_history import save_confirmed_bill


def _confirmed_bill(
    period: str,
    consumption: float,
    *,
    electricity_charges: float,
    fixed_charges: float,
    taxes: float,
    adjustments: float,
) -> dict[str, object]:
    values = {
        "billing_month": period,
        "units_consumed_kwh": consumption,
        "electricity_charges": electricity_charges,
        "fixed_charges": fixed_charges,
        "taxes": taxes,
        "adjustments": adjustments,
    }
    return {
        field: {
            "value": value,
            "verification_status": "user_confirmed",
        }
        for field, value in values.items()
    }


class FutureBillEstimateAppTests(unittest.TestCase):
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

    def test_future_estimate_uses_manual_inputs_not_saved_bill_charges(self) -> None:
        for period, consumption in (
            ("2026-01", 100),
            ("2026-02", 200),
            ("2026-03", 300),
        ):
            save_confirmed_bill(
                _confirmed_bill(
                    period,
                    consumption,
                    electricity_charges=9999,
                    fixed_charges=250,
                    taxes=750,
                    adjustments=80,
                )
            )

        with patch("backend.legacy_streamlit.ui_pages.invoke_wattwise_graph") as invoke_graph:
            app = open_page("future_bill")
            self.assertFalse(app.exception, app.exception)
            for key in (
                "future_bill_rate",
                "future_bill_fixed_charges",
                "future_bill_taxes",
                "future_bill_adjustments",
            ):
                self.assertIsNone(app.get_by_key(key).value)

            self.assertTrue(
                any(
                    "not copied from saved bills" in item.value.lower()
                    for item in app.caption
                )
            )
            app.get_by_key("future_bill_rate").set_value(3.5)
            app.get_by_key("future_bill_fixed_charges").set_value(40)
            app.get_by_key("future_bill_taxes").set_value(15)
            app.get_by_key("future_bill_adjustments").set_value(-5)
            app.form_submit_button(key="future_bill_estimate_submit").click().run(
                timeout=15
            )

        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any(
                "Estimated total payable" in item.label and item.value == "750.00"
                for item in app.metric
            )
        )
        self.assertTrue(
            any(
                item.value
                == (
                    "This is an estimate based on historical consumption and "
                    "user-provided billing values. Actual bills may differ."
                )
                for item in app.caption
            )
        )
        self.assertTrue(
            any(
                "Estimated Future Electricity Bill" in item.value
                for item in app.subheader
            )
        )
        invoke_graph.assert_not_called()

    def test_future_estimate_inputs_are_unavailable_without_prediction(self) -> None:
        app = open_page("future_bill")

        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any(
                "A future bill estimate is unavailable" in item.value
                for item in app.info
            )
        )
        self.assertNotIn(
            "future_bill_rate",
            [widget.key for widget in app.number_input],
        )

    def test_future_inputs_reset_when_the_predicted_period_changes(self) -> None:
        for period, consumption in (
            ("2026-01", 100),
            ("2026-02", 200),
            ("2026-03", 300),
        ):
            save_confirmed_bill(
                _confirmed_bill(
                    period,
                    consumption,
                    electricity_charges=9999,
                    fixed_charges=250,
                    taxes=750,
                    adjustments=80,
                )
            )

        app = open_page("future_bill")
        self.assertFalse(app.exception, app.exception)
        app.get_by_key("future_bill_rate").set_value(3.5)
        app.get_by_key("future_bill_fixed_charges").set_value(40)
        app.get_by_key("future_bill_taxes").set_value(15)
        app.get_by_key("future_bill_adjustments").set_value(-5)
        app.form_submit_button(key="future_bill_estimate_submit").click().run(
            timeout=15
        )
        self.assertFalse(app.exception, app.exception)

        save_confirmed_bill(
            _confirmed_bill(
                "2026-04",
                400,
                electricity_charges=9999,
                fixed_charges=250,
                taxes=750,
                adjustments=80,
            )
        )
        app.run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any("Predicted billing period: 2026-05" in item.value for item in app.caption)
        )
        for key in (
            "future_bill_rate",
            "future_bill_fixed_charges",
            "future_bill_taxes",
            "future_bill_adjustments",
        ):
            self.assertIsNone(app.get_by_key(key).value)


if __name__ == "__main__":
    unittest.main()
