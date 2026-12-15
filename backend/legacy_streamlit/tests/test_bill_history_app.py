from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from app_test_utils import open_page
from backend.services.bill_history import list_bill_records


def _sample_result() -> dict[str, object]:
    values = {
        "provider": "Synthetic Utility",
        "billing_month": "May 2026",
        "due_date": "2026-06-20",
        "units_consumed_kwh": 250.0,
        "previous_meter_reading": 100.0,
        "current_meter_reading": 350.0,
        "electricity_charges": 5000.0,
        "fixed_charges": 200.0,
        "taxes": 750.0,
        "adjustments": -50.0,
        "total_payable": 5900.0,
    }
    return {
        "file_name": "synthetic-bill.png",
        "file_type": "image",
        "extraction_method": "tesseract",
        "extracted_text": "PRIVATE SYNTHETIC OCR TEXT",
        "fields": {
            field_name: {
                "value": value,
                "confidence": 0.9,
                "confidence_status": "high",
                "verification_status": "unverified",
                "source_line": "PRIVATE SYNTHETIC OCR SOURCE",
            }
            for field_name, value in values.items()
        },
        "missing_fields": [],
        "warnings": [],
        "pages_processed": 1,
        "ocr_pages": 1,
        "text_pages": 0,
    }


def _tiny_png() -> bytes:
    image = Image.new("RGB", (4, 4), "white")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class BillHistoryAppTests(unittest.TestCase):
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

    def test_saving_requires_consent_and_deletion_requires_confirmation(self) -> None:
        app = open_page("bill_reader")
        self.assertFalse(app.exception, app.exception)

        with patch(
            "backend.legacy_streamlit.ui_pages.extract_bill_data",
            return_value=_sample_result(),
        ):
            app.file_uploader[0].upload("synthetic-bill.png", _tiny_png()).run(
                timeout=15
            )
            app.button(key="extract_bill").click().run(timeout=15)
            self.assertFalse(app.exception, app.exception)
            app.checkbox(key="confirm_bill_checkbox").check()
            app.button(key="confirm_bill_values_submit").click().run(timeout=15)

        self.assertFalse(app.exception, app.exception)
        self.assertEqual(
            app.session_state["confirmed_bill"]["billing_month"]["value"],
            "May 2026",
        )
        app.switch_page("pages/bill_management.py").run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        consent_key = (
            "bill_history_save_consent_"
            f"{app.session_state['bill_history_consent_revision']}"
        )

        app.button(key="save_confirmed_bill_history").click().run(timeout=15)
        self.assertTrue(
            any("Give consent before saving" in item.value for item in app.error)
        )
        self.assertEqual(list_bill_records(self.database_path), [])

        app.checkbox(key=consent_key).check()
        app.button(key="save_confirmed_bill_history").click().run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(len(list_bill_records(self.database_path)), 1)
        self.assertEqual(len(app.echarts_chart), 0)
        self.assertTrue(
            any("saved to local history" in item.value for item in app.success)
        )

        record_id = int(list_bill_records(self.database_path)[0]["id"])
        app.button(key="request_bill_history_delete").click().run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(len(list_bill_records(self.database_path)), 1)
        self.assertTrue(
            any("This cannot be undone" in item.value for item in app.warning)
        )

        app.button(key="confirm_bill_history_delete").click().run(timeout=15)
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(list_bill_records(self.database_path), [])
        self.assertTrue(
            any("No bills have been saved yet" in item.value for item in app.info)
        )
        self.assertGreater(record_id, 0)


if __name__ == "__main__":
    unittest.main()

