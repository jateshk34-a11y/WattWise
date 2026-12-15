"""Local SQLite storage for explicitly user-confirmed bill values."""

from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
import json
import re
import sqlite3
from contextlib import closing
from typing import Final, TypedDict, cast

from backend.services.validators import validate_billing_period, validate_numeric_value


PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_PATH: Final[Path] = PROJECT_ROOT / "data" / "bill_history.sqlite3"

_OPTIONAL_NUMERIC_FIELDS: Final[dict[str, tuple[str, bool]]] = {
    "electricity_charges": ("Electricity charges", False),
    "fixed_charges": ("Fixed charges", False),
    "taxes": ("Taxes", False),
    "adjustments": ("Adjustments", True),
    "total_payable": ("Total payable", False),
}

_EXTRA_FIELD_ALLOWLIST: Final[set[str]] = {
    "invoice_number", "customer_number", "meter_number", "issue_date",
    "reading_date", "due_date", "previous_meter_reading",
    "current_meter_reading", "additional_surcharge", "surcharge_phl",
    "electricity_duty", "sales_tax", "taxes_and_duties",
    "outstanding_balance", "previous_balance", "other_charges", "arrears",
    "amount_due", "amount_payable_before_due_date",
    "amount_payable_after_due_date", "late_payment_surcharge",
}


class BillHistoryRecord(TypedDict):
    id: int
    provider: str | None
    billing_period: str
    units_consumed_kwh: float
    electricity_charges: float | None
    fixed_charges: float | None
    taxes: float | None
    adjustments: float | None
    total_payable: float | None
    created_at: str
    connection_id: int | None
    extra_fields: dict[str, object]


class BillHistoryError(ValueError):
    """Raised when a confirmed bill record cannot be stored or retrieved."""


class DuplicateBillingPeriodError(BillHistoryError):
    """Raised when a record already exists for the billing period."""


def _database_path(db_path: Path | str | None) -> Path:
    return Path(db_path) if db_path is not None else DEFAULT_DATABASE_PATH


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _create_bill_records_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE bill_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT,
            billing_period TEXT NOT NULL,
            units_consumed_kwh REAL NOT NULL CHECK (units_consumed_kwh >= 0),
            electricity_charges REAL CHECK (electricity_charges IS NULL OR electricity_charges >= 0),
            fixed_charges REAL CHECK (fixed_charges IS NULL OR fixed_charges >= 0),
            taxes REAL CHECK (taxes IS NULL OR taxes >= 0),
            adjustments REAL,
            total_payable REAL CHECK (total_payable IS NULL OR total_payable >= 0),
            created_at TEXT NOT NULL,
            connection_id INTEGER REFERENCES connections(id) ON DELETE SET NULL,
            extra_fields_json TEXT NOT NULL DEFAULT '{}',
            is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
            data_source TEXT NOT NULL DEFAULT 'confirmed_bill'
                CHECK (data_source IN ('confirmed_bill', 'synthetic_demo'))
        )
        """
    )


def initialize_database(
    db_path: Path | str | None = None,
) -> Path:
    """Create the local history database and table if they do not exist."""
    path = _database_path(db_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(_connect(path)) as connection:
            existing = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bill_records'"
            ).fetchone()
            legacy_columns = (
                {row[1] for row in connection.execute("PRAGMA table_info(bill_records)")}
                if existing
                else set()
            )
            if existing and not {"connection_id", "extra_fields_json"}.issubset(legacy_columns):
                backup_path = path.with_name(
                    f"{path.stem}.pre_connections_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}{path.suffix}"
                )
                with closing(sqlite3.connect(backup_path)) as backup:
                    connection.backup(backup)
            has_identifiers = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='connection_identifiers'"
            ).fetchone()
            if not has_identifiers and connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='connections'"
            ).fetchone():
                backup_path = path.with_name(
                    f"{path.stem}.pre_identifiers_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}{path.suffix}"
                )
                with closing(sqlite3.connect(backup_path)) as backup:
                    connection.backup(backup)
            existing_connections = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='connections'"
            ).fetchone()
            if existing_connections:
                connection_columns = {row[1] for row in connection.execute("PRAGMA table_info(connections)")}
                if not {"primary_identifier_type", "primary_identifier_value"}.issubset(connection_columns):
                    backup_path = path.with_name(
                        f"{path.stem}.pre_primary_identifier_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}{path.suffix}"
                    )
                    with closing(sqlite3.connect(backup_path)) as backup:
                        connection.backup(backup)
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS connections (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        connection_name TEXT NOT NULL,
                        consumer_number TEXT NOT NULL,
                        normalized_consumer_number TEXT NOT NULL UNIQUE,
                        account_number TEXT,
                        contract_number TEXT,
                        primary_identifier_type TEXT NOT NULL DEFAULT 'Consumer Number',
                        primary_identifier_value TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                connection_columns = {row[1] for row in connection.execute("PRAGMA table_info(connections)")}
                if "primary_identifier_type" not in connection_columns:
                    connection.execute("ALTER TABLE connections ADD COLUMN primary_identifier_type TEXT NOT NULL DEFAULT 'Consumer Number'")
                if "primary_identifier_value" not in connection_columns:
                    connection.execute("ALTER TABLE connections ADD COLUMN primary_identifier_value TEXT")
                connection.execute(
                    "UPDATE connections SET primary_identifier_value=consumer_number WHERE primary_identifier_value IS NULL OR TRIM(primary_identifier_value)=''"
                )
                identifier_sql = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name='connection_identifiers'"
                ).fetchone()
                if identifier_sql and "UNIQUE(provider_key, identifier_type, normalized_value)" in (identifier_sql[0] or ""):
                    connection.execute("ALTER TABLE connection_identifiers RENAME TO connection_identifiers_legacy")
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS connection_identifiers (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        connection_id INTEGER NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
                        identifier_type TEXT NOT NULL,
                        identifier_value TEXT NOT NULL,
                        normalized_value TEXT NOT NULL,
                        provider_key TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        UNIQUE(connection_id, provider_key, identifier_type, normalized_value)
                    )"""
                )
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='connection_identifiers_legacy'"
                ).fetchone():
                    connection.execute(
                        """INSERT OR IGNORE INTO connection_identifiers
                           (connection_id, identifier_type, identifier_value, normalized_value, provider_key, created_at)
                           SELECT connection_id, identifier_type, identifier_value, normalized_value, provider_key, created_at
                           FROM connection_identifiers_legacy"""
                    )
                    connection.execute("DROP TABLE connection_identifiers_legacy")
                # Additively index the identifiers already held in the legacy columns.
                now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                for identifier_type, value_column in (
                    ("Consumer Number", "consumer_number"),
                    ("Account Number", "account_number"),
                    ("Contract Number", "contract_number"),
                ):
                    condition = " AND primary_identifier_type='Consumer Number'" if identifier_type == "Consumer Number" else ""
                    rows = connection.execute(
                        f"SELECT id, {value_column} FROM connections WHERE {value_column} IS NOT NULL AND TRIM({value_column}) <> ''{condition}"
                    ).fetchall()
                    for row in rows:
                        normalized = "".join(char for char in row[1].upper() if char.isalnum())
                        if normalized:
                            connection.execute(
                                "INSERT OR IGNORE INTO connection_identifiers(connection_id, identifier_type, identifier_value, normalized_value, created_at) VALUES (?, ?, ?, ?, ?)",
                                (row[0], identifier_type, row[1], normalized, now),
                            )
                existing = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bill_records'"
                ).fetchone()
                if not existing:
                    _create_bill_records_table(connection)
                else:
                    columns = {
                        row[1]
                        for row in connection.execute("PRAGMA table_info(bill_records)")
                    }
                    if not {"connection_id", "extra_fields_json"}.issubset(columns):
                        # Existing rows remain unassigned until a user acts.
                        connection.execute(
                            "ALTER TABLE bill_records RENAME TO bill_records_legacy"
                        )
                        connection.execute("DROP INDEX IF EXISTS idx_bill_records_connection_period")
                        _create_bill_records_table(connection)
                        preserved_columns = (
                            "id, provider, billing_period, units_consumed_kwh, "
                            "electricity_charges, fixed_charges, taxes, adjustments, "
                            "total_payable, created_at"
                        )
                        connection_value = "connection_id" if "connection_id" in columns else "NULL"
                        details_value = "extra_fields_json" if "extra_fields_json" in columns else "'{}'"
                        connection.execute(
                            f"INSERT INTO bill_records ({preserved_columns}, connection_id, extra_fields_json) "
                            f"SELECT {preserved_columns}, {connection_value}, {details_value} FROM bill_records_legacy"
                        )
                        connection.execute("DROP TABLE bill_records_legacy")
                    columns = {
                        row[1]
                        for row in connection.execute("PRAGMA table_info(bill_records)")
                    }
                    if "is_demo" not in columns:
                        connection.execute(
                            "ALTER TABLE bill_records ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1))"
                        )
                    if "data_source" not in columns:
                        connection.execute(
                            "ALTER TABLE bill_records ADD COLUMN data_source TEXT NOT NULL DEFAULT 'confirmed_bill' CHECK (data_source IN ('confirmed_bill', 'synthetic_demo'))"
                        )
                connection.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_bill_records_connection_period "
                    "ON bill_records(connection_id, billing_period) "
                    "WHERE connection_id IS NOT NULL"
                )
                connection.execute("PRAGMA user_version = 3")
    except (OSError, sqlite3.Error) as error:
        raise BillHistoryError(
            "WattWise could not initialize the local bill history database."
        ) from error
    return path


def _confirmed_value(
    confirmed_bill: Mapping[str, object],
    field_name: str,
    *,
    required: bool = False,
) -> object | None:
    field = confirmed_bill.get(field_name)
    if (
        not isinstance(field, Mapping)
        or field.get("verification_status") != "user_confirmed"
    ):
        if required:
            raise BillHistoryError(
                f"Confirm the {field_name.replace('_', ' ')} before saving this bill."
            )
        return None
    return field.get("value")


def _confirmed_provider(confirmed_bill: Mapping[str, object]) -> str | None:
    value = _confirmed_value(confirmed_bill, "provider")
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("Electricity provider must be text.")
    provider = value.strip()
    if not provider:
        return None
    if len(provider) > 200:
        raise ValueError("Electricity provider must be 200 characters or fewer.")
    return provider


def save_confirmed_bill(
    confirmed_bill: Mapping[str, object],
    db_path: Path | str | None = None,
    connection_id: int | None = None,
    *,
    is_demo: bool = False,
) -> int:
    """Save confirmed monthly usage and allowlisted optional bill amounts."""
    if not isinstance(confirmed_bill, Mapping):
        raise TypeError("Confirmed bill information must be a mapping.")
    if not isinstance(is_demo, bool):
        raise TypeError("Demo marker must be a boolean.")

    raw_period = _confirmed_value(confirmed_bill, "billing_month", required=True)
    billing_period = validate_billing_period(raw_period)
    units = validate_numeric_value(
        "Units consumed (kWh)",
        _confirmed_value(confirmed_bill, "units_consumed_kwh", required=True),
        required=True,
    )
    if units is None:
        raise BillHistoryError("Units consumed (kWh) are required to save this bill.")
    provider = _confirmed_provider(confirmed_bill)
    if connection_id is not None:
        if isinstance(connection_id, bool) or not isinstance(connection_id, int) or connection_id <= 0:
            raise ValueError("Connection ID must be a positive integer.")

    values: dict[str, float | None] = {}
    for field_name, (label, allow_negative) in _OPTIONAL_NUMERIC_FIELDS.items():
        values[field_name] = validate_numeric_value(
            label,
            _confirmed_value(confirmed_bill, field_name),
            allow_negative=allow_negative,
        )

    extra_fields: dict[str, object] = {}
    raw_extra_fields = confirmed_bill.get("extra_fields")
    if isinstance(raw_extra_fields, Mapping):
        for field_name, wrapped in raw_extra_fields.items():
            if field_name not in _EXTRA_FIELD_ALLOWLIST or not isinstance(wrapped, Mapping):
                continue
            if wrapped.get("verification_status") != "user_confirmed":
                continue
            value = wrapped.get("value")
            if isinstance(value, str):
                value = value.strip()
                if not value:
                    continue
                if len(value) > 500:
                    raise ValueError("Confirmed bill text fields must be 500 characters or fewer.")
            elif value is None:
                continue
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                value = validate_numeric_value(
                    field_name.replace("_", " "), value,
                    allow_negative=field_name in {"adjustments", "late_payment_surcharge"},
                )
            else:
                raise TypeError("Confirmed bill fields must contain text or numbers.")
            extra_fields[field_name] = value

    path = initialize_database(db_path)
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with closing(_connect(path)) as connection:
            with connection:
                if connection_id is None:
                    duplicate = connection.execute(
                        "SELECT 1 FROM bill_records WHERE connection_id IS NULL AND billing_period=?",
                        (billing_period,),
                    ).fetchone()
                else:
                    duplicate = connection.execute(
                        "SELECT 1 FROM connections WHERE id=?", (connection_id,)
                    ).fetchone()
                    if not duplicate:
                        raise BillHistoryError("Select a valid electricity connection before saving.")
                    duplicate = connection.execute(
                        "SELECT 1 FROM bill_records WHERE connection_id=? AND billing_period=?",
                        (connection_id, billing_period),
                    ).fetchone()
                if duplicate:
                    raise DuplicateBillingPeriodError(
                        f"A bill for {billing_period} already exists in this connection. Review it before saving another."
                    )
                cursor = connection.execute(
                    """
                    INSERT INTO bill_records (
                        provider, billing_period, units_consumed_kwh,
                        electricity_charges, fixed_charges, taxes,
                        adjustments, total_payable, created_at, connection_id,
                        extra_fields_json, is_demo, data_source
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        provider,
                        billing_period,
                        units,
                        values["electricity_charges"],
                        values["fixed_charges"],
                        values["taxes"],
                        values["adjustments"],
                        values["total_payable"],
                        created_at,
                        connection_id,
                        json.dumps(extra_fields, ensure_ascii=False, separators=(",", ":")),
                        int(is_demo),
                        "synthetic_demo" if is_demo else "confirmed_bill",
                    ),
                )
                return int(cursor.lastrowid)
    except sqlite3.IntegrityError as error:
        if "billing_period" in str(error):
            raise DuplicateBillingPeriodError(
                f"A bill for {billing_period} is already saved. "
                "Delete the existing record before saving a replacement."
            ) from error
        raise BillHistoryError(
            "WattWise could not save this bill record."
        ) from error
    except sqlite3.Error as error:
        raise BillHistoryError(
            "WattWise could not save this bill record."
        ) from error


def list_bill_records(
    db_path: Path | str | None = None,
    *,
    connection_id: int | None = None,
    unassigned_only: bool = False,
) -> list[BillHistoryRecord]:
    """Return saved bills in ascending billing-period order."""
    path = initialize_database(db_path)
    try:
        if connection_id is not None and unassigned_only:
            raise ValueError("Choose a connection or unassigned bills, not both.")
        if connection_id is not None and (isinstance(connection_id, bool) or connection_id <= 0):
            raise ValueError("Connection ID must be a positive integer.")
        with closing(_connect(path)) as connection:
            query = """SELECT id, provider, billing_period, units_consumed_kwh,
                       electricity_charges, fixed_charges, taxes, adjustments,
                       total_payable, created_at, connection_id, extra_fields_json,
                       is_demo, data_source FROM bill_records"""
            parameters: tuple[object, ...] = ()
            if connection_id is not None:
                query += " WHERE connection_id=?"
                parameters = (connection_id,)
            elif unassigned_only:
                query += " WHERE connection_id IS NULL"
            query += " ORDER BY billing_period ASC, id ASC"
            rows = connection.execute(query, parameters).fetchall()
    except sqlite3.Error as error:
        raise BillHistoryError(
            "WattWise could not read the local bill history."
        ) from error
    result: list[BillHistoryRecord] = []
    for row in rows:
        item = dict(row)
        raw_details = item.pop("extra_fields_json", "{}")
        try:
            details = json.loads(raw_details)
        except (TypeError, json.JSONDecodeError):
            details = {}
        item["extra_fields"] = details if isinstance(details, dict) else {}
        item["is_demo"] = bool(item.get("is_demo", 0))
        result.append(cast(BillHistoryRecord, item))
    return result


def delete_bill_record(
    record_id: int,
    db_path: Path | str | None = None,
) -> bool:
    """Delete one record by its internal ID; return whether it existed."""
    if isinstance(record_id, bool) or not isinstance(record_id, int) or record_id <= 0:
        raise ValueError("Bill record ID must be a positive integer.")

    path = initialize_database(db_path)
    try:
        with closing(_connect(path)) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM bill_records WHERE id = ?",
                    (record_id,),
                )
                return cursor.rowcount == 1
    except sqlite3.Error as error:
        raise BillHistoryError(
            "WattWise could not delete this bill record."
        ) from error
