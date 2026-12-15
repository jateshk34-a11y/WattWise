"""Request-scoped access to existing confirmed bill-history storage."""

from pathlib import Path

from backend.services.bill_history import list_bill_records


_ASSISTANT_BILL_FIELDS = (
    "provider",
    "billing_month",
    "due_date",
    "units_consumed_kwh",
    "per_unit_rate",
    "previous_meter_reading",
    "current_meter_reading",
    "electricity_charges",
    "fixed_charges",
    "taxes",
    "adjustments",
    "total_payable",
)


def load_confirmed_history(
    connection_id: int | None,
    database_path: Path | str,
) -> list[dict[str, object]]:
    """Load confirmed records through the existing SQLite history service."""
    records = list_bill_records(
        database_path,
        connection_id=connection_id,
        unassigned_only=connection_id is None,
    )
    return [dict(record) for record in records]


def load_latest_confirmed_bill(
    connection_id: int | None,
    database_path: Path | str,
) -> dict[str, dict[str, object]] | None:
    """Return only allowlisted bill fields; omit identifiers and OCR metadata."""
    history = load_confirmed_history(connection_id, database_path)
    if not history:
        return None

    record = history[-1]
    provider = record.get("provider")
    if record.get("is_demo"):
        provider = next(
            (
                item.get("provider")
                for item in reversed(history)
                if not item.get("is_demo") and item.get("provider")
            ),
            None,
        )
    extra_fields = record.get("extra_fields")
    extra = extra_fields if isinstance(extra_fields, dict) else {}
    values: dict[str, object] = {
        "provider": provider,
        "billing_month": record.get("billing_period"),
        "due_date": extra.get("due_date"),
        "units_consumed_kwh": record.get("units_consumed_kwh"),
        "per_unit_rate": extra.get("per_unit_rate"),
        "previous_meter_reading": extra.get("previous_meter_reading"),
        "current_meter_reading": extra.get("current_meter_reading"),
        "electricity_charges": record.get("electricity_charges"),
        "fixed_charges": record.get("fixed_charges"),
        "taxes": record.get("taxes"),
        "adjustments": record.get("adjustments"),
        "total_payable": record.get("total_payable"),
    }
    return {
        field: {
            "value": values[field],
            "verification_status": (
                "user_confirmed"
                if values[field] is not None
                else "user_confirmed_unavailable"
            ),
        }
        for field in _ASSISTANT_BILL_FIELDS
    }
