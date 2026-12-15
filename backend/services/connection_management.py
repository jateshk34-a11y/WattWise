"""Connection lifecycle helpers backed by the existing local SQLite database."""

from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
from contextlib import closing

from backend.services.bill_history import (
    BillHistoryError,
    DuplicateBillingPeriodError,
    initialize_database,
    _connect,
    _database_path,
)


class DuplicateConnectionError(BillHistoryError):
    """The Consumer Number is already attached to another connection."""


def normalize_consumer_number(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def _text(value: object, field: str, *, required: bool = False, limit: int = 120) -> str | None:
    if value is None:
        if required:
            raise ValueError(f"{field} is required.")
        return None
    if not isinstance(value, str):
        raise TypeError(f"{field} must be text.")
    result = value.strip()
    if not result:
        if required:
            raise ValueError(f"{field} is required.")
        return None
    if len(result) > limit:
        raise ValueError(f"{field} must be {limit} characters or fewer.")
    return result


def _id(value: object, field: str = "Connection ID") -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field} must be a positive integer.")
    return value


def create_connection(
    connection_name: object,
    consumer_number: object = None,
    account_number: object = None,
    contract_number: object = None,
    db_path: Path | str | None = None,
    identifiers: object = None,
) -> int:
    name = _text(connection_name, "Connection name", required=True, limit=100)
    consumer = _text(consumer_number, "Consumer Number")
    assert name is not None
    account = _text(account_number, "Account Number")
    contract = _text(contract_number, "Contract Number")
    if identifiers is None:
        identifiers = []
    if not isinstance(identifiers, list):
        raise TypeError("Identifiers must be a list.")
    parsed_identifiers: list[tuple[str, str, str]] = []
    for entry in identifiers:
        if not isinstance(entry, Mapping):
            raise TypeError("Each identifier must include a type and value.")
        identifier_type = _text(entry.get("identifier_type"), "Identifier type", required=True, limit=50)
        identifier_value = _text(entry.get("identifier_value"), "Identifier value", required=True)
        provider = _text(entry.get("provider"), "Provider", limit=100) or ""
        assert identifier_type and identifier_value
        normalized_value = normalize_consumer_number(identifier_value)
        if len(normalized_value) < 3:
            raise ValueError("Identifier values must contain at least three letters or digits.")
        parsed_identifiers.append((identifier_type, identifier_value, provider))
    primary_candidates = ([('Consumer Number', consumer)] if consumer else [])
    if account:
        primary_candidates.append(('Account Number', account))
    if contract:
        primary_candidates.append(('Contract Number', contract))
    primary_candidates.extend((kind, value) for kind, value, _ in parsed_identifiers)
    if not primary_candidates:
        raise ValueError("Provide at least one Consumer, Account, Contract, or other typed identifier.")
    primary_type, primary_value = primary_candidates[0]
    normalized = normalize_consumer_number(consumer) if consumer else f"ALT{normalize_consumer_number(primary_type)}{normalize_consumer_number(primary_value)}"
    path = initialize_database(db_path)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with closing(_connect(path)) as db:
            with db:
                result = db.execute(
                    """INSERT INTO connections(connection_name, consumer_number,
                       normalized_consumer_number, account_number, contract_number,
                       primary_identifier_type, primary_identifier_value, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (name, consumer or primary_value, normalized, account, contract,
                     primary_type, primary_value, now, now),
                )
                connection_id = int(result.lastrowid)
                base_identifiers = [
                    ("Consumer Number", consumer, ""),
                    ("Account Number", account, ""),
                    ("Contract Number", contract, ""),
                ]
                all_identifiers = [item for item in base_identifiers if item[1]] + parsed_identifiers
                for identifier_type, identifier_value, provider in all_identifiers:
                    db.execute(
                        "INSERT INTO connection_identifiers(connection_id, identifier_type, identifier_value, normalized_value, provider_key, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (connection_id, identifier_type, identifier_value,
                         normalize_consumer_number(identifier_value), provider.casefold(), now),
                    )
                return connection_id
    except sqlite3.IntegrityError as error:
        if "normalized_consumer_number" in str(error):
            raise DuplicateConnectionError("A connection already exists for this Consumer Number.") from error
        if "connection_identifiers" in str(error):
            raise DuplicateConnectionError("This identifier is already assigned to another connection.") from error
        raise BillHistoryError("WattWise could not create this connection.") from error
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not create this connection.") from error


def list_connections(db_path: Path | str | None = None) -> list[dict[str, object]]:
    path = initialize_database(db_path)
    try:
        with closing(_connect(path)) as db:
            rows = db.execute(
                """SELECT c.id, c.connection_name, c.consumer_number, c.account_number,
                          c.contract_number, c.primary_identifier_type, c.primary_identifier_value,
                          c.created_at, c.updated_at,
                          COUNT(b.id) AS bill_count, MAX(b.billing_period) AS latest_billing_month,
                          (SELECT b2.total_payable FROM bill_records b2
                           WHERE b2.connection_id=c.id ORDER BY b2.billing_period DESC, b2.id DESC LIMIT 1)
                          AS latest_bill_amount
                   FROM connections c LEFT JOIN bill_records b ON b.connection_id=c.id
                   GROUP BY c.id ORDER BY c.connection_name COLLATE NOCASE, c.id"""
            ).fetchall()
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not read electricity connections.") from error
    result = [dict(row) for row in rows]
    for item in result:
        item["identifiers"] = list_connection_identifiers(item["id"], db_path)
    return result


def list_connection_identifiers(connection_id: object, db_path: Path | str | None = None) -> list[dict[str, object]]:
    connection_id = _id(connection_id)
    path = initialize_database(db_path)
    try:
        with closing(_connect(path)) as db:
            rows = db.execute(
                "SELECT identifier_type, identifier_value, provider_key FROM connection_identifiers WHERE connection_id=? ORDER BY id",
                (connection_id,),
            ).fetchall()
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not read connection identifiers.") from error
    return [dict(row) for row in rows]


def add_connection_identifier(
    connection_id: object,
    identifier_type: object,
    identifier_value: object,
    provider: object = None,
    db_path: Path | str | None = None,
) -> None:
    connection_id = _id(connection_id)
    kind = _text(identifier_type, "Identifier type", required=True, limit=50)
    value = _text(identifier_value, "Identifier value", required=True)
    provider_text = _text(provider, "Provider", limit=100) or ""
    assert kind and value
    normalized = normalize_consumer_number(value)
    if len(normalized) < 3:
        raise ValueError("Identifier values must contain at least three letters or digits.")
    path = initialize_database(db_path)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with closing(_connect(path)) as db:
            with db:
                if not db.execute("SELECT 1 FROM connections WHERE id=?", (connection_id,)).fetchone():
                    raise KeyError("Connection not found.")
                db.execute(
                    "INSERT INTO connection_identifiers(connection_id, identifier_type, identifier_value, normalized_value, provider_key, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (connection_id, kind, value, normalized, provider_text.casefold(), now),
                )
    except sqlite3.IntegrityError as error:
        raise DuplicateConnectionError("This identifier is already assigned to another connection.") from error
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not save this connection identifier.") from error


def find_connection_by_identifier(
    identifier_type: object,
    identifier_value: object,
    provider: object = None,
    db_path: Path | str | None = None,
) -> dict[str, object] | None:
    kind = _text(identifier_type, "Identifier type", required=True, limit=50)
    value = _text(identifier_value, "Identifier value", required=True)
    provider_text = _text(provider, "Provider", limit=100) or ""
    assert kind and value
    normalized = normalize_consumer_number(value)
    path = initialize_database(db_path)
    try:
        with closing(_connect(path)) as db:
            query = """SELECT DISTINCT c.id, c.connection_name, c.consumer_number, c.account_number,
                                c.contract_number, c.primary_identifier_type, c.primary_identifier_value,
                                i.identifier_type, i.identifier_value
                         FROM connection_identifiers i JOIN connections c ON c.id=i.connection_id
                         WHERE lower(i.identifier_type)=lower(?) AND i.normalized_value=?"""
            args: tuple[object, ...] = (kind, normalized)
            if provider_text:
                query += " AND i.provider_key IN ('', lower(?))"
                args += (provider_text,)
            rows = db.execute(query, args).fetchall()
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not match this identifier.") from error
    # An ambiguous identifier never produces an automatic connection suggestion.
    if len(rows) != 1:
        return None
    result = dict(rows[0])
    result["match_confidence"] = "exact_identifier"
    return result


def get_connection(connection_id: object, db_path: Path | str | None = None) -> dict[str, object] | None:
    connection_id = _id(connection_id)
    path = initialize_database(db_path)
    try:
        with closing(_connect(path)) as db:
            row = db.execute(
                "SELECT id, connection_name, consumer_number, account_number, contract_number, primary_identifier_type, primary_identifier_value, created_at, updated_at FROM connections WHERE id=?",
                (connection_id,),
            ).fetchone()
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not read this connection.") from error
    if not row:
        return None
    result = dict(row)
    result["identifiers"] = list_connection_identifiers(connection_id, db_path)
    return result


def find_connection_by_consumer_number(
    consumer_number: object, db_path: Path | str | None = None
) -> dict[str, object] | None:
    consumer = _text(consumer_number, "Consumer Number", required=True)
    assert consumer is not None
    normalized = normalize_consumer_number(consumer)
    path = initialize_database(db_path)
    try:
        with closing(_connect(path)) as db:
            row = db.execute(
                "SELECT id, connection_name, consumer_number, account_number, contract_number FROM connections WHERE normalized_consumer_number=?",
                (normalized,),
            ).fetchone()
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not match this connection.") from error
    return dict(row) if row else None


def update_connection(
    connection_id: object, updates: Mapping[str, object], db_path: Path | str | None = None
) -> None:
    connection_id = _id(connection_id)
    allowed = {"connection_name", "consumer_number", "account_number", "contract_number"}
    if not isinstance(updates, Mapping) or not updates or set(updates) - allowed:
        raise ValueError("Provide one or more valid connection fields to update.")
    existing = get_connection(connection_id, db_path)
    if existing is None:
        raise KeyError("Connection not found.")
    values: dict[str, object] = {}
    if "connection_name" in updates:
        values["connection_name"] = _text(updates["connection_name"], "Connection name", required=True, limit=100)
    if "consumer_number" in updates:
        consumer = _text(updates["consumer_number"], "Consumer Number", required=True)
        assert consumer is not None
        normalized = normalize_consumer_number(consumer)
        if len(normalized) < 3:
            raise ValueError("Consumer Number must contain at least three letters or digits.")
        values["consumer_number"] = consumer
        values["normalized_consumer_number"] = normalized
        if existing.get("primary_identifier_type") == "Consumer Number":
            values["primary_identifier_value"] = consumer
    for field, label in (("account_number", "Account Number"), ("contract_number", "Contract Number")):
        if field in updates:
            values[field] = _text(updates[field], label)
            if existing.get("primary_identifier_type") == label and values[field]:
                values["primary_identifier_value"] = values[field]
    values["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    assignments = ", ".join(f"{field}=?" for field in values)
    try:
        with closing(_connect(_database_path(db_path))) as db:
            with db:
                db.execute(
                    f"UPDATE connections SET {assignments} WHERE id=?",
                    (*values.values(), connection_id),
                )
                for field, identifier_type in (
                    ("consumer_number", "Consumer Number"),
                    ("account_number", "Account Number"),
                    ("contract_number", "Contract Number"),
                ):
                    if field not in values:
                        continue
                    db.execute(
                        "DELETE FROM connection_identifiers WHERE connection_id=? AND identifier_type=? AND provider_key=''",
                        (connection_id, identifier_type),
                    )
                    identifier_value = values[field]
                    if identifier_value:
                        db.execute(
                            "INSERT INTO connection_identifiers(connection_id, identifier_type, identifier_value, normalized_value, created_at) VALUES (?, ?, ?, ?, ?)",
                            (connection_id, identifier_type, identifier_value,
                             normalize_consumer_number(identifier_value), datetime.now(timezone.utc).isoformat(timespec="seconds")),
                        )
    except sqlite3.IntegrityError as error:
        if "normalized_consumer_number" in str(error):
            raise DuplicateConnectionError("A connection already exists for this Consumer Number.") from error
        raise BillHistoryError("WattWise could not update this connection.") from error
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not update this connection.") from error


def delete_connection(connection_id: object, db_path: Path | str | None = None) -> bool:
    connection_id = _id(connection_id)
    path = initialize_database(db_path)
    try:
        with closing(_connect(path)) as db:
            with db:
                if not db.execute("SELECT 1 FROM connections WHERE id=?", (connection_id,)).fetchone():
                    return False
                # Existing bills are preserved and become explicitly unassigned.
                db.execute("UPDATE bill_records SET connection_id=NULL WHERE connection_id=?", (connection_id,))
                db.execute("DELETE FROM connections WHERE id=?", (connection_id,))
                return True
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not delete this connection.") from error


def assign_bill_to_connection(
    bill_id: object, connection_id: object, db_path: Path | str | None = None
) -> None:
    bill_id = _id(bill_id, "Bill ID")
    connection_id = _id(connection_id)
    path = initialize_database(db_path)
    try:
        with closing(_connect(path)) as db:
            with db:
                record = db.execute("SELECT billing_period FROM bill_records WHERE id=?", (bill_id,)).fetchone()
                if not record:
                    raise KeyError("Bill record not found.")
                if not db.execute("SELECT 1 FROM connections WHERE id=?", (connection_id,)).fetchone():
                    raise LookupError("Connection not found.")
                duplicate = db.execute(
                    "SELECT 1 FROM bill_records WHERE connection_id=? AND billing_period=? AND id<>?",
                    (connection_id, record["billing_period"], bill_id),
                ).fetchone()
                if duplicate:
                    raise DuplicateBillingPeriodError(
                        f"This connection already has a bill for {record['billing_period']}. Review the existing bill first."
                    )
                db.execute("UPDATE bill_records SET connection_id=? WHERE id=?", (connection_id, bill_id))
    except sqlite3.Error as error:
        raise BillHistoryError("WattWise could not assign this bill.") from error
