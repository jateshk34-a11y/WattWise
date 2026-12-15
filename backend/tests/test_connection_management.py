import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.services.bill_history import (
    DuplicateBillingPeriodError,
    list_bill_records,
    save_confirmed_bill,
    initialize_database,
)
from backend.services.connection_management import (
    DuplicateConnectionError,
    assign_bill_to_connection,
    create_connection,
    delete_connection,
    find_connection_by_consumer_number,
    find_connection_by_identifier,
    list_connections,
    update_connection,
)


def confirmed(value):
    return {"value": value, "verification_status": "user_confirmed"}


def bill(month, usage, connection_id=None):
    return {
        "connection_id": connection_id,
        "billing_month": confirmed(month),
        "units_consumed_kwh": confirmed(usage),
        "total_payable": confirmed(usage * 2),
        "extra_fields": {
            "due_date": confirmed("2026-02-11"),
            "sales_tax": confirmed(75),
            "source_line": {"value": "must not persist", "verification_status": "unverified"},
        },
        "raw_ocr_text": "must not persist",
    }


class ConnectionManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "nested" / "history.sqlite3"

    def test_migrates_legacy_bill_schema_transactionally_without_assigning_rows(self):
        self.database.parent.mkdir(parents=True)
        db = sqlite3.connect(self.database)
        with db:
            db.execute("""CREATE TABLE bill_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT,
                billing_period TEXT NOT NULL UNIQUE, units_consumed_kwh REAL NOT NULL,
                electricity_charges REAL, fixed_charges REAL, taxes REAL,
                adjustments REAL, total_payable REAL, created_at TEXT NOT NULL)""")
            db.execute("INSERT INTO bill_records VALUES (17,'Example','2025-07',172,900,0,0,0,900,'2025-08-01T00:00:00+00:00')")
        db.close()
        initialize_database(self.database)
        migrated = list_bill_records(self.database)
        self.assertEqual(len(migrated), 1)
        self.assertEqual(migrated[0]["id"], 17)
        self.assertEqual(migrated[0]["units_consumed_kwh"], 172)
        self.assertIsNone(migrated[0]["connection_id"])
        self.assertTrue(any(self.database.parent.glob("*.pre_connections_*.sqlite3")))

    def test_additive_identifier_migration_keeps_existing_connection_and_indexes_legacy_ids(self):
        self.database.parent.mkdir(parents=True)
        db = sqlite3.connect(self.database)
        with db:
            db.execute("""CREATE TABLE connections (
                id INTEGER PRIMARY KEY AUTOINCREMENT, connection_name TEXT NOT NULL,
                consumer_number TEXT NOT NULL, normalized_consumer_number TEXT NOT NULL UNIQUE,
                account_number TEXT, contract_number TEXT, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL)""")
            db.execute("INSERT INTO connections VALUES (8,'Main home','12-345678','12345678','ACCT-11','CONT-22','2025-01-01','2025-01-01')")
        db.close()

        migrated = list_connections(self.database)

        self.assertEqual(migrated[0]["id"], 8)
        self.assertEqual(migrated[0]["primary_identifier_type"], "Consumer Number")
        self.assertEqual(migrated[0]["primary_identifier_value"], "12-345678")
        self.assertEqual(find_connection_by_identifier("Account Number", "ACCT-11", db_path=self.database)["id"], 8)
        self.assertTrue(any(self.database.parent.glob("*.pre_identifiers_*.sqlite3")))

    def test_consumer_number_matching_crud_and_duplicate_prevention(self):
        home = create_connection("Home", " 12-345 678 ", "Account A", "Contract A", self.database)
        shop = create_connection("Shop", "987654321", db_path=self.database)
        self.assertNotEqual(home, shop)
        self.assertEqual(find_connection_by_consumer_number("12345678", self.database)["id"], home)
        with self.assertRaises(DuplicateConnectionError):
            create_connection("Duplicate", "12 345-678", db_path=self.database)
        update_connection(home, {"connection_name": "Main home"}, self.database)
        self.assertEqual(list_connections(self.database)[0]["connection_name"], "Main home")

    def test_typed_identifiers_are_stored_separately_and_ambiguous_matches_are_not_suggested(self):
        home = create_connection(
            "Home", "12345678", db_path=self.database,
            identifiers=[{"identifier_type": "Reference Number", "identifier_value": "LESCO-REF-9123", "provider": "LESCO"}],
        )
        match = find_connection_by_identifier("Reference Number", "LESCO REF 9123", "LESCO", self.database)
        self.assertEqual(match["id"], home)
        self.assertEqual(match["identifier_type"], "Reference Number")
        self.assertEqual(list_connections(self.database)[0]["identifiers"][-1]["identifier_value"], "LESCO-REF-9123")
        create_connection(
            "Shop", "87654321", db_path=self.database,
            identifiers=[{"identifier_type": "Reference Number", "identifier_value": "LESCO-REF-9123", "provider": "LESCO"}],
        )
        self.assertIsNone(find_connection_by_identifier("Reference Number", "LESCO-REF-9123", "LESCO", self.database))

    def test_reference_only_connection_does_not_need_a_consumer_number(self):
        connection_id = create_connection(
            "Rental flat", db_path=self.database,
            identifiers=[{"identifier_type": "Reference Number", "identifier_value": "REF-7654321", "provider": "MEPCO"}],
        )
        connection = next(item for item in list_connections(self.database) if item["id"] == connection_id)
        self.assertEqual(connection["primary_identifier_type"], "Reference Number")
        self.assertEqual(connection["primary_identifier_value"], "REF-7654321")
        self.assertIsNone(find_connection_by_consumer_number("REF-7654321", self.database))
        self.assertEqual(find_connection_by_identifier("Reference Number", "REF-7654321", "MEPCO", self.database)["id"], connection_id)

    def test_bill_isolation_duplicate_month_assignment_and_safe_connection_delete(self):
        home = create_connection("Home", "12345678", db_path=self.database)
        shop = create_connection("Shop", "87654321", db_path=self.database)
        home_bill = save_confirmed_bill(bill("2025-07", 172, home), self.database, home)
        shop_bill = save_confirmed_bill(bill("2025-07", 89, shop), self.database, shop)
        self.assertEqual(len(list_bill_records(self.database, connection_id=home)), 1)
        self.assertEqual(list_bill_records(self.database, connection_id=home)[0]["units_consumed_kwh"], 172)
        self.assertEqual(list_bill_records(self.database, connection_id=shop)[0]["units_consumed_kwh"], 89)
        with self.assertRaises(DuplicateBillingPeriodError):
            save_confirmed_bill(bill("2025-07", 999, home), self.database, home)
        self.assertEqual(list_bill_records(self.database, connection_id=home)[0]["extra_fields"]["sales_tax"], 75.0)
        self.assertNotIn("source_line", list_bill_records(self.database, connection_id=home)[0]["extra_fields"])

        legacy_id = save_confirmed_bill(bill("2025-08", 80), self.database)
        assign_bill_to_connection(legacy_id, home, self.database)
        self.assertEqual({r["id"] for r in list_bill_records(self.database, connection_id=home)}, {home_bill, legacy_id})
        self.assertTrue(delete_connection(shop, self.database))
        self.assertEqual(list_bill_records(self.database, unassigned_only=True)[0]["id"], shop_bill)


if __name__ == "__main__":
    unittest.main()
