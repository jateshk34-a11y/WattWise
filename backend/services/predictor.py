"""Consumption-only estimates from confirmed, saved monthly bill history."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Literal, TypedDict

from backend.services.validators import (
    are_consecutive_billing_periods,
    next_billing_period,
    validate_billing_period,
    validate_numeric_value,
)


MINIMUM_HISTORY_MONTHS = 3
PREDICTION_METHOD = (
    "Arithmetic mean of the three most recent consecutive saved months."
)
RELIABILITY_WARNING = (
    "This is an estimate based on a small history, not a guaranteed result. "
    "Actual use can differ as household usage, weather, or other conditions change."
)


class ConsumptionPrediction(TypedDict):
    status: Literal[
        "predicted",
        "insufficient_records",
        "insufficient_consecutive_records",
    ]
    valid_months: int
    additional_records_needed: int
    additional_consecutive_months_needed: int
    predicted_period: str | None
    predicted_consumption_kwh: float | None
    historical_months_used: list[str]
    method: str
    explanation: str
    reliability_warning: str


def predict_next_month_consumption(
    records: Sequence[Mapping[str, object]],
) -> ConsumptionPrediction:
    """Estimate next-month kWh from the latest three consecutive saved months.

    Pass records returned by the local bill-history API, which only stores
    explicitly user-confirmed consumption values.
    """
    monthly_values: dict[str, float] = {}
    for record in records:
        if (
            "verification_status" in record
            and record.get("verification_status") != "user_confirmed"
        ):
            continue
        period = validate_billing_period(record.get("billing_period"))
        if period in monthly_values:
            raise ValueError(f"History contains duplicate billing period {period}.")
        consumption = validate_numeric_value(
            "Units consumed (kWh)",
            record.get("units_consumed_kwh"),
            required=True,
        )
        if consumption is None:
            raise ValueError("Units consumed (kWh) is required for prediction.")
        monthly_values[period] = consumption

    chronological_periods = sorted(monthly_values)
    valid_months = len(chronological_periods)
    consecutive_tail_length = 0
    for index in range(valid_months - 1, -1, -1):
        consecutive_tail_length += 1
        if index == 0 or not are_consecutive_billing_periods(
            chronological_periods[index - 1],
            chronological_periods[index],
        ):
            break

    additional_records_needed = max(0, MINIMUM_HISTORY_MONTHS - valid_months)
    additional_consecutive_months_needed = max(
        0,
        MINIMUM_HISTORY_MONTHS - consecutive_tail_length,
    )
    base_result: ConsumptionPrediction = {
        "status": "insufficient_records",
        "valid_months": valid_months,
        "additional_records_needed": additional_records_needed,
        "additional_consecutive_months_needed": (
            additional_consecutive_months_needed
        ),
        "predicted_period": None,
        "predicted_consumption_kwh": None,
        "historical_months_used": [],
        "method": PREDICTION_METHOD,
        "explanation": "",
        "reliability_warning": RELIABILITY_WARNING,
    }

    if valid_months < MINIMUM_HISTORY_MONTHS:
        base_result["explanation"] = (
            f"At least {MINIMUM_HISTORY_MONTHS} confirmed monthly records are "
            f"required. Save {additional_records_needed} more "
            f"{'record' if additional_records_needed == 1 else 'records'}."
        )
        return base_result

    latest_periods = chronological_periods[-MINIMUM_HISTORY_MONTHS:]
    if not all(
        are_consecutive_billing_periods(first, second)
        for first, second in zip(latest_periods, latest_periods[1:])
    ):
        base_result["status"] = "insufficient_consecutive_records"
        base_result["explanation"] = (
            "A prediction requires the latest three saved periods to be "
            "consecutive. No missing month is filled or treated as observed."
        )
        return base_result

    recent_values = [monthly_values[period] for period in latest_periods]
    average = float(
        sum((Decimal(str(value)) for value in recent_values), Decimal(0))
        / Decimal(MINIMUM_HISTORY_MONTHS)
    )
    base_result.update(
        {
            "status": "predicted",
            "additional_records_needed": 0,
            "additional_consecutive_months_needed": 0,
            "predicted_period": next_billing_period(latest_periods[-1]),
            "predicted_consumption_kwh": average,
            "historical_months_used": latest_periods,
            "explanation": (
                f"Average consumption from {', '.join(latest_periods)}. "
                "Only the latest three consecutive saved months were used."
            ),
        }
    )
    return base_result
