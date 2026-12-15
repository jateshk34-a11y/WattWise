import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path

from backend.services.bill_history import (
    BillHistoryError,
    DuplicateBillingPeriodError,
    delete_bill_record,
    initialize_database,
    list_bill_records,
    save_confirmed_bill,
)
from backend.services.connection_management import create_connection
from backend.agent.tools import load_latest_confirmed_bill


def _field(value: object, status: str = "user_confirmed") -> dict[str, object]:
    return {
        "value": value,
        "verification_status": status,
        "source_line": "PRIVATE OCR SOURCE",
    }


def _confirmed_bill(
    billing_month: object = "May 2026",
    units: object = 250.0,
) -> dict[str, object]:
    return {
        "provider": _field("Example Utility"),
        "billing_month": _field(billing_month),
        "units_consumed_kwh": _field(units),
        "electricity_charges": _field(5000.0),
        "fixed_charges": _field(200.0),
        "taxes": _field(750.0),
        "adjustments": _field(-50.0),
        "total_payable": _field(5900.0),
        "raw_ocr_text": "PRIVATE RAW OCR",
        "account_number": _field("PRIVATE ACCOUNT NUMBER"),
    }


class BillHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.database_path = (
            Path(self.temporary_directory.name) / "nested" / "history.sqlite3"
        )

    def test_database_creation_is_idempotent_and_uses_allowlisted_columns(self) -> None:
        self.assertEqual(initialize_database(self.database_path), self.database_path)
        initialize_database(self.database_path)

        with closing(sqlite3.connect(self.database_path)) as connection:
            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(bill_records)")
            }

        self.assertTrue(
            {
                "provider",
                "billing_period",
                "units_consumed_kwh",
                "total_payable",
            }.issubset(columns)
        )
        self.assertFalse(
            {"raw_ocr_text", "source_line", "account_number", "meter_reading"}
            & columns
        )

    def test_saves_and_retrieves_confirmed_records_in_chronological_order(self) -> None:
        save_confirmed_bill(_confirmed_bill("March 2026"), self.database_path)
        save_confirmed_bill(_confirmed_bill("2026-01", 100), self.database_path)

        records = list_bill_records(self.database_path)

        self.assertEqual(
            [record["billing_period"] for record in records],
            ["2026-01", "2026-03"],
        )
        self.assertEqual(records[0]["units_consumed_kwh"], 100.0)
        self.assertEqual(records[1]["provider"], "Example Utility")
        self.assertEqual(records[1]["total_payable"], 5900.0)

    def test_demo_source_is_explicit_and_original_source_stays_non_demo(self) -> None:
        original_id = save_confirmed_bill(_confirmed_bill("2026-01"), self.database_path)
        demo_id = save_confirmed_bill(
            _confirmed_bill("2026-02"), self.database_path, is_demo=True
        )
        records = {record["id"]: record for record in list_bill_records(self.database_path)}

        self.assertFalse(records[original_id]["is_demo"])
        self.assertEqual(records[original_id]["data_source"], "confirmed_bill")
        self.assertTrue(records[demo_id]["is_demo"])
        self.assertEqual(records[demo_id]["data_source"], "synthetic_demo")

    def test_assistant_uses_the_connection_provider_without_exposing_demo_source_text(self) -> None:
        connection_id = create_connection("QA Home", "QA-DEMO-2001", db_path=self.database_path)
        save_confirmed_bill(_confirmed_bill("2026-01"), self.database_path, connection_id)
        demo_bill = _confirmed_bill("2026-02")
        demo_bill["provider"] = _field("Synthetic demo")
        save_confirmed_bill(demo_bill, self.database_path, connection_id, is_demo=True)

        assistant_bill = load_latest_confirmed_bill(connection_id, self.database_path)
        stored_demo = list_bill_records(self.database_path, connection_id=connection_id)[-1]

        self.assertEqual(assistant_bill["provider"]["value"], "Example Utility")
        self.assertEqual(stored_demo["provider"], "Synthetic demo")
        self.assertTrue(stored_demo["is_demo"])

    def test_delete_requires_a_valid_id_and_reports_missing_records(self) -> None:
        record_id = save_confirmed_bill(_confirmed_bill(), self.database_path)

        self.assertTrue(delete_bill_record(record_id, self.database_path))
        self.assertFalse(delete_bill_record(record_id, self.database_path))
        self.assertEqual(list_bill_records(self.database_path), [])
        with self.assertRaises(ValueError):
            delete_bill_record(True, self.database_path)

    def test_duplicate_billing_period_is_rejected_without_overwriting(self) -> None:
        save_confirmed_bill(_confirmed_bill(units=250), self.database_path)

        with self.assertRaises(DuplicateBillingPeriodError):
            save_confirmed_bill(_confirmed_bill(units=999), self.database_path)

        self.assertEqual(
            list_bill_records(self.database_path)[0]["units_consumed_kwh"],
            250.0,
        )

    def test_invalid_billing_period_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Billing period"):
            save_confirmed_bill(_confirmed_bill("2026-13"), self.database_path)

    def test_negative_and_invalid_consumption_are_rejected(self) -> None:
        for value in (-1, float("nan"), True, "250"):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    save_confirmed_bill(
                        _confirmed_bill(units=value),
                        self.database_path,
                    )

    def test_required_fields_must_be_explicitly_confirmed(self) -> None:
        for field_name in ("billing_month", "units_consumed_kwh"):
            with self.subTest(field=field_name):
                bill = _confirmed_bill()
                bill[field_name] = _field(
                    bill[field_name]["value"],
                    status="unverified",
                )
                with self.assertRaisesRegex(BillHistoryError, "Confirm"):
                    save_confirmed_bill(bill, self.database_path)

        self.assertFalse(self.database_path.exists())

    def test_missing_optional_values_are_stored_as_null(self) -> None:
        bill = {
            "billing_month": _field("May 2026"),
            "units_consumed_kwh": _field(0),
            "electricity_charges": _field(None),
            "fixed_charges": _field(None),
            "taxes": _field(None),
            "adjustments": _field(None),
            "total_payable": _field(None),
        }

        save_confirmed_bill(bill, self.database_path)
        record = list_bill_records(self.database_path)[0]

        self.assertEqual(record["units_consumed_kwh"], 0.0)
        for field_name in (
            "provider",
            "electricity_charges",
            "fixed_charges",
            "taxes",
            "adjustments",
            "total_payable",
        ):
            self.assertIsNone(record[field_name])

    def test_unconfirmed_optional_values_are_not_saved(self) -> None:
        bill = _confirmed_bill()
        bill["taxes"] = _field(750.0, status="unverified")
        bill["provider"] = _field("Unconfirmed Provider", status="unverified")

        save_confirmed_bill(bill, self.database_path)
        record = list_bill_records(self.database_path)[0]

        self.assertIsNone(record["taxes"])
        self.assertIsNone(record["provider"])

    def test_raw_ocr_source_lines_and_identifiers_are_never_persisted(self) -> None:
        save_confirmed_bill(_confirmed_bill(), self.database_path)

        record = list_bill_records(self.database_path)[0]
        database_bytes = self.database_path.read_bytes()

        self.assertNotIn("raw_ocr_text", record)
        self.assertNotIn("source_line", record)
        self.assertNotIn("account_number", record)
        self.assertNotIn(b"PRIVATE RAW OCR", database_bytes)
        self.assertNotIn(b"PRIVATE OCR SOURCE", database_bytes)
        self.assertNotIn(b"PRIVATE ACCOUNT NUMBER", database_bytes)


if __name__ == "__main__":
    unittest.main()
