"""Descriptive consumption analytics for saved bill history."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import TypedDict

from backend.services.validators import (
    are_consecutive_billing_periods,
    next_billing_period,
    validate_billing_period,
    validate_numeric_value,
)


class ConsumptionPoint(TypedDict):
    billing_period: str
    units_consumed_kwh: float


class ConsumptionChange(TypedDict):
    from_period: str
    to_period: str
    change_kwh: float
    change_percent: float | None


class MonthlyConsumptionSummary(TypedDict):
    billing_period: str
    units_consumed_kwh: float
    change_from_previous_kwh: float | None
    change_from_previous_percent: float | None
    comparison_status: str


class MonthlyTrendPoint(TypedDict):
    billing_period: str
    units_consumed_kwh: float | None
    observed: bool


class YearlyConsumptionSummary(TypedDict):
    year: str
    total_observed_consumption_kwh: float
    average_observed_monthly_consumption_kwh: float
    highest_consumption: ConsumptionPoint
    lowest_consumption: ConsumptionPoint
    observed_months: int
    unobserved_periods: list[str]
    is_complete_year: bool
    status: str


class ConsumptionAnalysis(TypedDict):
    total_saved_bills: int
    months_with_consumption: int
    average_monthly_consumption_kwh: float | None
    highest_consumption: ConsumptionPoint | None
    lowest_consumption: ConsumptionPoint | None
    monthly_summaries: list[MonthlyConsumptionSummary]
    monthly_trend_data: list[MonthlyTrendPoint]
    month_to_month_changes: list[ConsumptionChange]
    chronological_consumption: list[ConsumptionPoint]
    missing_periods: list[str]
    yearly_summaries: list[YearlyConsumptionSummary]
    history_status: str


def _yearly_summaries(
    chronological: list[ConsumptionPoint],
) -> list[YearlyConsumptionSummary]:
    records_by_year: dict[str, list[ConsumptionPoint]] = {}
    for record in chronological:
        year = str(record["billing_period"])[:4]
        records_by_year.setdefault(year, []).append(record)

    summaries: list[YearlyConsumptionSummary] = []
    for year, records in sorted(records_by_year.items()):
        observed_periods = {
            str(record["billing_period"])
            for record in records
        }
        unobserved_periods = [
            f"{year}-{month:02d}"
            for month in range(1, 13)
            if f"{year}-{month:02d}" not in observed_periods
        ]
        values = [
            Decimal(str(record["units_consumed_kwh"]))
            for record in records
        ]
        total = sum(values, Decimal(0))
        total_kwh = validate_numeric_value(
            "Observed annual consumption (kWh)",
            total,
            required=True,
        )
        if total_kwh is None:
            raise ValueError("Observed annual consumption (kWh) is required.")
        observed_months = len(records)
        is_complete_year = observed_months == 12
        summaries.append(
            YearlyConsumptionSummary(
                year=year,
                total_observed_consumption_kwh=total_kwh,
                average_observed_monthly_consumption_kwh=float(
                    total / Decimal(observed_months)
                ),
                highest_consumption=max(
                    records,
                    key=lambda item: float(item["units_consumed_kwh"]),
                ),
                lowest_consumption=min(
                    records,
                    key=lambda item: float(item["units_consumed_kwh"]),
                ),
                observed_months=observed_months,
                unobserved_periods=unobserved_periods,
                is_complete_year=is_complete_year,
                status=(
                    "Complete year"
                    if is_complete_year
                    else f"Partial year ({observed_months}/12 months observed)"
                ),
            )
        )
    return summaries


def analyze_consumption(
    records: Sequence[Mapping[str, object]],
) -> ConsumptionAnalysis:
    """Summarize confirmed saved usage without filling gaps or inferring values."""
    chronological: list[ConsumptionPoint] = []
    seen_periods: set[str] = set()
    for record in records:
        if (
            "verification_status" in record
            and record.get("verification_status") != "user_confirmed"
        ):
            continue
        period = validate_billing_period(record.get("billing_period"))
        if period in seen_periods:
            raise ValueError(f"History contains duplicate billing period {period}.")
        seen_periods.add(period)
        consumption = validate_numeric_value(
            "Units consumed (kWh)",
            record.get("units_consumed_kwh"),
            required=True,
        )
        if consumption is None:
            raise ValueError("Units consumed (kWh) is required for analysis.")
        chronological.append(
            ConsumptionPoint(
                billing_period=period,
                units_consumed_kwh=consumption,
            )
        )
    chronological.sort(key=lambda item: str(item["billing_period"]))

    if not chronological:
        return {
            "total_saved_bills": 0,
            "months_with_consumption": 0,
            "average_monthly_consumption_kwh": None,
            "highest_consumption": None,
            "lowest_consumption": None,
            "monthly_summaries": [],
            "monthly_trend_data": [],
            "month_to_month_changes": [],
            "chronological_consumption": [],
            "missing_periods": [],
            "yearly_summaries": [],
            "history_status": "No saved bill history yet.",
        }

    values = [float(item["units_consumed_kwh"]) for item in chronological]
    average = float(
        sum((Decimal(str(value)) for value in values), Decimal(0))
        / Decimal(len(values))
    )
    highest = max(chronological, key=lambda item: float(item["units_consumed_kwh"]))
    lowest = min(chronological, key=lambda item: float(item["units_consumed_kwh"]))

    monthly_summaries: list[MonthlyConsumptionSummary] = []
    for index, current in enumerate(chronological):
        current_period = str(current["billing_period"])
        change_kwh: float | None = None
        change_percent: float | None = None
        if index == 0:
            comparison_status = "no_previous_period"
        else:
            previous = chronological[index - 1]
            previous_period = str(previous["billing_period"])
            if not are_consecutive_billing_periods(
                previous_period,
                current_period,
            ):
                comparison_status = "missing_periods"
            else:
                previous_value = Decimal(str(previous["units_consumed_kwh"]))
                current_value = Decimal(str(current["units_consumed_kwh"]))
                difference = current_value - previous_value
                validated_difference = validate_numeric_value(
                    "Monthly consumption difference (kWh)",
                    difference,
                    required=True,
                    allow_negative=True,
                )
                if validated_difference is None:
                    raise ValueError(
                        "Monthly consumption difference (kWh) is required."
                    )
                change_kwh = validated_difference
                if previous_value == 0:
                    comparison_status = "previous_month_zero"
                else:
                    validated_percentage = validate_numeric_value(
                        "Monthly consumption change (%)",
                        (difference / previous_value) * Decimal(100),
                        required=True,
                        allow_negative=True,
                    )
                    if validated_percentage is None:
                        raise ValueError(
                            "Monthly consumption change (%) is required."
                        )
                    change_percent = validated_percentage
                    comparison_status = "compared"
        monthly_summaries.append(
            MonthlyConsumptionSummary(
                billing_period=current_period,
                units_consumed_kwh=float(current["units_consumed_kwh"]),
                change_from_previous_kwh=change_kwh,
                change_from_previous_percent=change_percent,
                comparison_status=comparison_status,
            )
        )

    missing_periods: list[str] = []
    for left, right in zip(chronological, chronological[1:]):
        current = next_billing_period(left["billing_period"])
        right_period = str(right["billing_period"])
        while current != right_period:
            missing_periods.append(current)
            current = next_billing_period(current)

    observed_by_period = {
        str(item["billing_period"]): float(item["units_consumed_kwh"])
        for item in chronological
    }
    monthly_trend_data: list[MonthlyTrendPoint] = []
    current_period = str(chronological[0]["billing_period"])
    last_period = str(chronological[-1]["billing_period"])
    while True:
        observed = current_period in observed_by_period
        monthly_trend_data.append(
            MonthlyTrendPoint(
                billing_period=current_period,
                units_consumed_kwh=(
                    observed_by_period[current_period] if observed else None
                ),
                observed=observed,
            )
        )
        if current_period == last_period:
            break
        current_period = next_billing_period(current_period)

    changes: list[ConsumptionChange] = []
    for index, summary in enumerate(monthly_summaries):
        if summary["comparison_status"] not in (
            "compared",
            "previous_month_zero",
        ):
            continue
        change_kwh = summary["change_from_previous_kwh"]
        if change_kwh is None:
            continue
        previous_period = str(chronological[index - 1]["billing_period"])
        current_period = summary["billing_period"]
        changes.append(
            ConsumptionChange(
                from_period=previous_period,
                to_period=current_period,
                change_kwh=change_kwh,
                change_percent=summary["change_from_previous_percent"],
            )
        )

    if len(chronological) == 1:
        history_status = (
            "One saved period is available; month-to-month changes require "
            "two consecutive saved months."
        )
    elif missing_periods:
        history_status = (
            "History is incomplete. Missing periods: "
            + ", ".join(missing_periods)
            + ". Changes are shown only for consecutive saved months."
        )
    else:
        history_status = "Saved history covers consecutive billing periods."

    return {
        "total_saved_bills": len(chronological),
        "months_with_consumption": len(chronological),
        "average_monthly_consumption_kwh": average,
        "highest_consumption": highest,
        "lowest_consumption": lowest,
        "monthly_summaries": monthly_summaries,
        "monthly_trend_data": monthly_trend_data,
        "month_to_month_changes": changes,
        "chronological_consumption": chronological,
        "missing_periods": missing_periods,
        "yearly_summaries": _yearly_summaries(chronological),
        "history_status": history_status,
    }
