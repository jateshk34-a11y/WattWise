"""Safe comparisons between two confirmed saved bill records."""

from collections.abc import Mapping
from decimal import Decimal
from typing import Literal, TypedDict

from backend.services.validators import (
    are_consecutive_billing_periods,
    billing_period_index,
    validate_billing_period,
    validate_numeric_value,
)


class BillComparison(TypedDict):
    previous_period: str
    current_period: str
    periods_consecutive: bool
    previous_provider: str | None
    current_provider: str | None
    provider_status: Literal["same", "different", "unknown"]
    provider_warning: str | None
    consumption_difference_kwh: float
    consumption_percentage_change: float | None
    electricity_charges_difference: float | None
    total_payable_difference: float | None


def _confirmed_record_value(
    record: Mapping[str, object],
    field_name: str,
) -> object:
    if (
        "verification_status" in record
        and record.get("verification_status") != "user_confirmed"
    ):
        raise ValueError("Bill comparisons require confirmed saved records.")
    return record.get(field_name)


def _provider_value(record: Mapping[str, object]) -> str | None:
    value = record.get("provider")
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("Electricity provider must be text.")
    provider = value.strip()
    return provider or None


def _difference(
    field_name: str,
    previous_record: Mapping[str, object],
    current_record: Mapping[str, object],
) -> float | None:
    previous = validate_numeric_value(
        field_name,
        previous_record.get(field_name),
    )
    current = validate_numeric_value(
        field_name,
        current_record.get(field_name),
    )
    if previous is None or current is None:
        return None
    result = validate_numeric_value(
        f"{field_name} difference",
        Decimal(str(current)) - Decimal(str(previous)),
        required=True,
        allow_negative=True,
    )
    if result is None:
        raise ValueError(f"{field_name} difference is required.")
    return result


def compare_bills(
    previous_record: Mapping[str, object],
    current_record: Mapping[str, object],
) -> BillComparison:
    """Compare two saved bills without inferring unavailable amounts."""
    if not isinstance(previous_record, Mapping) or not isinstance(
        current_record,
        Mapping,
    ):
        raise TypeError("Both bill records must be mappings.")

    previous_period = validate_billing_period(
        _confirmed_record_value(previous_record, "billing_period")
    )
    current_period = validate_billing_period(
        _confirmed_record_value(current_record, "billing_period")
    )
    if billing_period_index(current_period) <= billing_period_index(previous_period):
        raise ValueError("The current bill period must follow the previous period.")

    previous_consumption = validate_numeric_value(
        "Units consumed (kWh)",
        _confirmed_record_value(previous_record, "units_consumed_kwh"),
        required=True,
    )
    current_consumption = validate_numeric_value(
        "Units consumed (kWh)",
        _confirmed_record_value(current_record, "units_consumed_kwh"),
        required=True,
    )
    if previous_consumption is None or current_consumption is None:
        raise ValueError("Both bills require confirmed consumption.")

    difference = validate_numeric_value(
        "Consumption difference (kWh)",
        Decimal(str(current_consumption)) - Decimal(str(previous_consumption)),
        required=True,
        allow_negative=True,
    )
    if difference is None:
        raise ValueError("Consumption difference (kWh) is required.")
    percentage = None
    if previous_consumption != 0:
        percentage = validate_numeric_value(
            "Consumption percentage change",
            (
                Decimal(str(difference))
                / Decimal(str(previous_consumption))
                * Decimal(100)
            ),
            required=True,
            allow_negative=True,
        )

    previous_provider = _provider_value(previous_record)
    current_provider = _provider_value(current_record)
    provider_warning: str | None
    if previous_provider is None or current_provider is None:
        provider_status: Literal["same", "different", "unknown"] = "unknown"
        provider_warning = (
            "A provider name is unavailable for one or both bills, so the "
            "provider match cannot be verified."
        )
    elif previous_provider.casefold() != current_provider.casefold():
        provider_status = "different"
        provider_warning = (
            "Provider names differ. Consumption and amount differences are "
            "shown, but charges may reflect different tariffs or bill structures."
        )
    else:
        provider_status = "same"
        provider_warning = None

    return BillComparison(
        previous_period=previous_period,
        current_period=current_period,
        periods_consecutive=are_consecutive_billing_periods(
            previous_period,
            current_period,
        ),
        previous_provider=previous_provider,
        current_provider=current_provider,
        provider_status=provider_status,
        provider_warning=provider_warning,
        consumption_difference_kwh=difference,
        consumption_percentage_change=percentage,
        electricity_charges_difference=_difference(
            "electricity_charges",
            previous_record,
            current_record,
        ),
        total_payable_difference=_difference(
            "total_payable",
            previous_record,
            current_record,
        ),
    )
