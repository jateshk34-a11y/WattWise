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


class AnalyticsAppTests(unittest.TestCase):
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
    def test_empty_history_shows_empty_state_without_charts(self) -> None:
        app = open_page("dashboard")

        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any("Your overview will appear" in item.value for item in app.info)
        )
        self.assertEqual(len(app.echarts_chart), 0)
        metrics = {metric.label: metric.value for metric in app.metric}
        self.assertEqual(metrics["Total saved bills"], "0")
        self.assertEqual(metrics["Latest consumption"], "Unavailable")
        rendered_text = "\n".join(item.value for item in app.title)
        self.assertIn("Welcome to WattWise", rendered_text)
        self.assertFalse(app.file_uploader)
        self.assertFalse(app.form)

    def test_analytics_charts_partial_multiyear_history(self) -> None:
        for period, consumption in (
            ("2025-12", 100),
            ("2026-01", 0),
            ("2026-03", 300),
        ):
            save_confirmed_bill(_confirmed_bill(period, consumption))

        app = open_page("analytics")

        self.assertFalse(app.exception, app.exception)
        self.assertEqual(len(app.echarts_chart), 4)
        metrics = {metric.label: metric.value for metric in app.metric}
        self.assertEqual(metrics["Saved months"], "3")
        self.assertEqual(metrics["Average monthly consumption"], "133.33 kWh")
        self.assertEqual(metrics["Highest consumption"], "300.00 kWh")
        self.assertEqual(metrics["Lowest consumption"], "0.00 kWh")
        headings = [item.value for item in app.subheader]
        self.assertTrue(
            any("Monthly consumption trend" in heading for heading in headings)
        )
        self.assertTrue(
            any("Yearly consumption summary" in heading for heading in headings)
        )
        self.assertTrue(
            any("month-to-month changes" in heading.lower() for heading in headings)
        )
        self.assertTrue(
            any(
                "Historical consumption comparison" in heading
                for heading in headings
            )
        )
        self.assertTrue(
            any(
                "No values are inferred for missing months" in item.value
                and "2026-02" in item.value
                for item in app.info
            )
        )
        self.assertTrue(
            any(
                "partial-year totals are not complete annual totals"
                in item.value.lower()
                for item in app.caption
            )
        )

    def test_single_saved_month_handles_unavailable_percentage_chart(self) -> None:
        save_confirmed_bill(_confirmed_bill("2026-01", 0))

        app = open_page("analytics")

        self.assertFalse(app.exception, app.exception)
        self.assertEqual(len(app.echarts_chart), 3)
        self.assertTrue(
            any(
                "No consecutive saved months are available for comparison"
                in item.value
                for item in app.info
            )
        )

    def test_bill_comparison_discloses_nonconsecutive_periods(self) -> None:
        save_confirmed_bill(_confirmed_bill("2026-01", 100))
        save_confirmed_bill(_confirmed_bill("2026-03", 125))

        app = open_page("bill_comparison")

        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any(
                "not consecutive" in item.value.lower()
                for item in app.warning
            )
        )
        self.assertTrue(
            any(
                "2026-01" in item.value and "2026-03" in item.value
                for item in app.caption
            )
        )

    def test_recommendations_distinguish_personalized_and_general_suggestions(
        self,
    ) -> None:
        save_confirmed_bill(_confirmed_bill("2026-01", 100))
        save_confirmed_bill(_confirmed_bill("2026-02", 140))

        app = open_page("recommendations")

        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any(
                "Observations from your confirmed history" in item.value
                for item in app.subheader
            )
        )
        rendered_text = "\n".join(item.value for item in app.markdown)
        self.assertIn("increased by 40.00 kWh", rendered_text)
        self.assertIn("General suggestions", [item.value for item in app.subheader])

    def test_historical_assistant_context_requires_consent_and_is_not_replayed_after_withdrawal(
        self,
    ) -> None:
        for period, consumption in (
            ("2026-01", 100),
            ("2026-02", 120),
            ("2026-03", 140),
        ):
            save_confirmed_bill(_confirmed_bill(period, consumption))

        app = open_page("dashboard")
        self.assertFalse(app.exception, app.exception)
        self.assertFalse(
            app.session_state["assistant_historical_context_consent"]
        )

        with patch(
            "backend.legacy_streamlit.ui_pages.invoke_wattwise_graph",
            return_value={"answer": "First mocked response.", "error": None},
        ) as invoke_graph:
            app.get_by_key("open_assistant_panel").click().run(timeout=15)
            invoke_graph.assert_not_called()
            app.get_by_key("assistant_chat_prompt").set_value(
                "Explain my recent usage."
            )
            app.get_by_key("send_assistant_message").click().run(timeout=15)

        self.assertFalse(app.exception, app.exception)
        first_request = invoke_graph.call_args.args[0]
        self.assertFalse(first_request["historical_context_consent"])
        self.assertIsNone(first_request["historical_context"])

        app.checkbox(key="assistant_historical_context_consent").check().run(
            timeout=15
        )
        with patch(
            "backend.legacy_streamlit.ui_pages.invoke_wattwise_graph",
            return_value={"answer": "Second mocked response.", "error": None},
        ) as invoke_graph:
            app.get_by_key("assistant_chat_prompt").set_value(
                "Summarize my saved history."
            )
            app.get_by_key("send_assistant_message").click().run(timeout=15)

        self.assertFalse(app.exception, app.exception)
        second_request = invoke_graph.call_args.args[0]
        self.assertTrue(second_request["historical_context_consent"])
        context = second_request["historical_context"]
        self.assertEqual(
            [item["period"] for item in context["monthly_observations"]],
            ["2026-01", "2026-02", "2026-03"],
        )
        self.assertNotIn("previous_provider", repr(context))
        self.assertNotIn("current_provider", repr(context))

        app.checkbox(key="assistant_historical_context_consent").uncheck().run(
            timeout=15
        )
        with patch(
            "backend.legacy_streamlit.ui_pages.invoke_wattwise_graph",
            return_value={"answer": "Third mocked response.", "error": None},
        ) as invoke_graph:
            app.get_by_key("assistant_chat_prompt").set_value("Explain generally.")
            app.get_by_key("send_assistant_message").click().run(timeout=15)

        self.assertFalse(app.exception, app.exception)
        third_request = invoke_graph.call_args.args[0]
        self.assertFalse(third_request["historical_context_consent"])
        self.assertIsNone(third_request["historical_context"])
        self.assertNotIn(
            "Second mocked response.",
            repr(third_request["conversation_history"]),
        )

        self.assertIn(
            "Third mocked response.",
            repr(app.session_state["chat_messages"]),
        )
        app.get_by_key("close_assistant_panel").click().run(timeout=15)
        self.assertTrue(app.get_by_key("open_assistant_panel"))
        app.switch_page("pages/insights.py").run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertIn(
            "Third mocked response.",
            repr(app.session_state["chat_messages"]),
        )
        with patch(
            "backend.legacy_streamlit.ui_pages.invoke_wattwise_graph",
        ) as invoke_graph:
            app.get_by_key("open_assistant_panel").click().run(timeout=15)
            invoke_graph.assert_not_called()
        self.assertTrue(
            any(
                item.value == "Third mocked response."
                for item in app.markdown
            )
        )

    def test_pdf_report_button_creates_an_in_memory_download(self) -> None:
        save_confirmed_bill(_confirmed_bill("2026-01", 100))

        app = open_page("pdf_reports")
        self.assertFalse(app.exception, app.exception)
        app.button(key="generate_pdf_report").click().run(timeout=15)

        self.assertFalse(app.exception, app.exception)
        report_bytes = app.session_state["pdf_report_bytes"]
        self.assertTrue(report_bytes.startswith(b"%PDF-"))
        self.assertIn("pdf_report_signature", app.session_state)


if __name__ == "__main__":
    unittest.main()

