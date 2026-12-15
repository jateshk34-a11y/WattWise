from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from app_test_utils import open_page

def _sample_result() -> dict[str, object]:
    field_names = [
        "provider",
        "billing_month",
        "due_date",
        "units_consumed_kwh",
        "previous_meter_reading",
        "current_meter_reading",
        "electricity_charges",
        "fixed_charges",
        "taxes",
        "adjustments",
        "total_payable",
    ]
    values = {
        "units_consumed_kwh": 250.0,
        "electricity_charges": 5000.0,
        "fixed_charges": 200.0,
        "taxes": 750.0,
        "adjustments": -50.0,
    }
    fields = {
        name: {
            "value": values.get(name),
            "confidence": 0.9 if name in values else 0.0,
            "confidence_status": "high" if name in values else "not_found",
            "verification_status": "unverified" if name in values else "not_found",
            "source_line": f"{name}: {values[name]}" if name in values else None,
        }
        for name in field_names
    }
    return {
        "file_name": "synthetic-bill.png",
        "file_type": "image",
        "extraction_method": "tesseract",
        "extracted_text": "Units Consumed: 250 kWh",
        "fields": fields,
        "missing_fields": [name for name in field_names if name not in values],
        "warnings": ["Some bill fields were not found."],
        "pages_processed": 1,
        "ocr_pages": 1,
        "text_pages": 0,
    }


def _tiny_png(color: str = "white") -> bytes:
    image = Image.new("RGB", (4, 4), color)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class BillReaderAppTests(unittest.TestCase):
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

    def test_chat_shows_safe_configuration_errors_without_crashing(self) -> None:
        app = open_page("dashboard", timeout=10)
        app.get_by_key("open_assistant_panel").click().run(timeout=10)

        with patch(
            "backend.legacy_streamlit.ui_pages.invoke_wattwise_graph",
            return_value={
                "answer": "Missing GROQ_API_KEY. Configure the local .env file.",
                "error": "Missing GROQ_API_KEY. Configure the local .env file.",
            },
        ):
            app.get_by_key("assistant_chat_prompt").set_value("Explain my bill.")
            app.get_by_key("send_assistant_message").click().run(timeout=10)

        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any("Configure the local .env file" in item.value for item in app.error)
        )
        self.assertTrue(app.session_state["chat_messages"][-1]["is_error"])

    def test_chat_uses_mocked_groq_and_keeps_session_history(self) -> None:
        app = open_page("dashboard", timeout=10)
        app.get_by_key("open_assistant_panel").click().run(timeout=10)
        self.assertFalse(app.exception, app.exception)

        with patch(
            "backend.legacy_streamlit.ui_pages.invoke_wattwise_graph",
            return_value={"answer": "A mocked answer in Roman Urdu.", "error": None},
        ) as invoke_graph:
            app.get_by_key("assistant_chat_prompt").set_value(
                "Explain my bill in Roman Urdu."
            )
            app.get_by_key("send_assistant_message").click().run(timeout=10)

        self.assertFalse(app.exception, app.exception)
        self.assertEqual(len(app.session_state["chat_messages"]), 2)
        self.assertEqual(
            app.session_state["chat_messages"][1]["content"],
            "A mocked answer in Roman Urdu.",
        )
        invoke_graph.assert_called_once()
        self.assertTrue(
            any(
                "may be sent to GroqCloud" in item.value
                for item in app.caption
            )
        )

        with patch(
            "backend.legacy_streamlit.ui_pages.invoke_wattwise_graph",
            return_value={"answer": "Second mocked response.", "error": None},
        ) as invoke_graph:
            app.get_by_key("assistant_chat_prompt").set_value(
                "What are fixed charges?"
            )
            app.get_by_key("send_assistant_message").click().run(timeout=10)

        self.assertFalse(app.exception, app.exception)
        call_history = invoke_graph.call_args.args[0]["conversation_history"]
        self.assertEqual(len(call_history), 2)
        self.assertEqual(call_history[0]["role"], "user")
        self.assertEqual(call_history[1]["role"], "assistant")

        app.button(key="clear_assistant_chat").click().run(timeout=10)
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.session_state["chat_messages"], [])

    def test_chat_receives_only_the_current_calculator_result(self) -> None:
        app = open_page("calculator", timeout=10)

        app.get_by_key("calc_units").set_value(10)
        app.get_by_key("calc_rate").set_value(2)
        app.get_by_key("calc_fixed").set_value(5)
        app.get_by_key("calc_taxes").set_value(1)
        app.get_by_key("calc_adjustments").set_value(-1)
        app.button(key="calculate_bill_submit").click().run(timeout=10)
        self.assertFalse(app.exception, app.exception)
        app.get_by_key("open_assistant_panel").click().run(timeout=10)
        self.assertFalse(app.exception, app.exception)

        with patch(
            "backend.legacy_streamlit.ui_pages.invoke_wattwise_graph",
            return_value={"answer": "This is an estimate.", "error": None},
        ) as invoke_graph:
            app.get_by_key("assistant_chat_prompt").set_value(
                "Explain my bill estimate."
            )
            app.get_by_key("send_assistant_message").click().run(timeout=10)

        self.assertFalse(app.exception, app.exception)
        graph_input = invoke_graph.call_args.args[0]
        self.assertEqual(
            graph_input["calculator_result"]["total_payable"],
            25.0,
        )
        self.assertEqual(graph_input["question"], "Explain my bill estimate.")

    def test_uploaded_bill_extraction_renders_text_and_editable_fields(self) -> None:
        app = open_page("bill_reader", timeout=10)
        self.assertFalse(app.exception, app.exception)

        with patch(
            "backend.legacy_streamlit.ui_pages.extract_bill_data",
            return_value=_sample_result(),
        ):
            app.file_uploader[0].upload("synthetic-bill.png", _tiny_png()).run(
                timeout=10
            )
            app.button(key="extract_bill").click().run(timeout=10)

        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any("Units Consumed: 250 kWh" in item.value for item in app.text_area)
        )
        self.assertEqual(len(app.data_editor), 1)
        self.assertTrue(app.checkbox[0].label.startswith("I reviewed these values"))

    def test_confirmed_bill_values_prefill_calculator(self) -> None:
        app = open_page("bill_reader", timeout=10)
        with patch(
            "backend.legacy_streamlit.ui_pages.extract_bill_data",
            return_value=_sample_result(),
        ):
            app.file_uploader[0].upload("synthetic-bill.png", _tiny_png()).run(
                timeout=10
            )
            app.button(key="extract_bill").click().run(timeout=10)

            app.session_state["bill_fields_editor"] = {
                "edited_rows": {
                    3: {"Value": "251"},
                    6: {"Value": "5020"},
                },
                "added_rows": [],
                "deleted_rows": [],
            }
            app.checkbox[0].check()
            app.button(key="confirm_bill_values_submit").click().run(timeout=10)

        self.assertFalse(app.exception, app.exception)
        self.assertEqual(
            app.session_state["confirmed_bill"]["units_consumed_kwh"]["value"],
            251.0,
        )
        app.switch_page("pages/bill_management.py").run(timeout=10)
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.get_by_key("calc_units").value, 251.0)
        self.assertEqual(app.get_by_key("calc_rate").value, 20.0)
        self.assertEqual(app.get_by_key("calc_fixed").value, 200.0)
        self.assertEqual(app.get_by_key("calc_taxes").value, 750.0)
        self.assertEqual(app.get_by_key("calc_adjustments").value, -50.0)
        app.button(key="calculate_bill_submit").click().run(timeout=10)
        self.assertFalse(app.exception, app.exception)
        self.assertTrue(
            any(
                metric.label == "Estimated total payable"
                and metric.value == "5,920.00"
                for metric in app.metric
            )
        )
        app.switch_page("pages/bill_management.py").run(timeout=10)
        app.file_uploader[0].upload("another-bill.png", _tiny_png("black")).run(
            timeout=10
        )
        self.assertFalse(app.exception, app.exception)
        self.assertIsNone(app.session_state.get("confirmed_bill"))
        self.assertIsNone(app.session_state["calc_units"])

    def test_zero_consumption_prefills_calculator_without_inventing_a_rate(self) -> None:
        result = _sample_result()
        result["fields"]["units_consumed_kwh"]["value"] = 0.0
        result["fields"]["electricity_charges"]["value"] = 0.0
        result["extracted_text"] = "Units Consumed: 0 kWh"
        app = open_page("bill_reader", timeout=30)

        with patch(
            "backend.legacy_streamlit.ui_pages.extract_bill_data",
            return_value=result,
        ):
            app.file_uploader[0].upload("zero-units.png", _tiny_png()).run(timeout=30)
            app.button(key="extract_bill").click().run(timeout=30)
            app.checkbox[0].check()
            app.button(key="confirm_bill_values_submit").click().run(timeout=30)

        self.assertFalse(app.exception, app.exception)
        self.assertEqual(
            app.session_state["confirmed_bill"]["units_consumed_kwh"]["value"],
            0.0,
        )
        self.assertEqual(app.session_state["calc_units"], 0.0)
        self.assertIsNone(app.session_state["calc_rate"])
        app.switch_page("pages/bill_management.py").run(timeout=30)
        self.assertEqual(app.get_by_key("calc_units").value, 0.0)


if __name__ == "__main__":
    unittest.main()

