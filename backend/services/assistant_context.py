"""Build a minimal structured summary for consented assistant requests."""

from collections.abc import Mapping
from typing import TypedDict

from backend.services.bill_comparison import BillComparison
from backend.services.data_analyzer import ConsumptionAnalysis
from backend.services.predictor import ConsumptionPrediction
from backend.services.recommendations import RecommendationAnalysis


class HistoricalAssistantContext(TypedDict):
    monthly_observations: list[dict[str, object]]
    monthly_summary: dict[str, object]
    yearly_summaries: list[dict[str, object]]
    bill_comparison: dict[str, object] | None
    prediction: dict[str, object] | None
    recommendations: list[dict[str, str]]
    future_bill_estimate: dict[str, object] | None


_RECOMMENDATION_CODES = {
    "recent_usage_increase",
    "recent_usage_decrease",
    "above_recent_baseline",
    "switch_off_unused",
    "review_usage_habits",
}


def build_historical_assistant_context(
    analysis: ConsumptionAnalysis,
    recommendations: RecommendationAnalysis,
    *,
    comparison: BillComparison | None = None,
    prediction: ConsumptionPrediction | None = None,
    future_estimate: Mapping[str, object] | None = None,
) -> HistoricalAssistantContext:
    """Keep only recent numeric summaries and allowlisted recommendation codes."""
    monthly_observations = [
        {
            "period": item["billing_period"],
            "consumption_kwh": item["units_consumed_kwh"],
        }
        for item in analysis["chronological_consumption"][-12:]
    ]

    latest_change: dict[str, object] | None = None
    if analysis["monthly_summaries"]:
        latest_index = len(analysis["monthly_summaries"]) - 1
        latest = analysis["monthly_summaries"][latest_index]
        if latest["comparison_status"] in {
            "compared",
            "previous_month_zero",
        } and latest_index > 0:
            previous = analysis["chronological_consumption"][latest_index - 1]
            latest_change = {
                "from_period": previous["billing_period"],
                "to_period": latest["billing_period"],
                "change_kwh": latest["change_from_previous_kwh"],
                "change_percent": latest["change_from_previous_percent"],
            }

    highest = analysis["highest_consumption"]
    lowest = analysis["lowest_consumption"]
    monthly_summary: dict[str, object] = {
        "observed_months": analysis["months_with_consumption"],
        "average_kwh": analysis["average_monthly_consumption_kwh"],
        "highest_period": highest["billing_period"] if highest else None,
        "highest_kwh": highest["units_consumed_kwh"] if highest else None,
        "lowest_period": lowest["billing_period"] if lowest else None,
        "lowest_kwh": lowest["units_consumed_kwh"] if lowest else None,
        "internal_missing_period_count": len(analysis["missing_periods"]),
        "latest_consecutive_change": latest_change,
    }

    yearly_summaries = [
        {
            "year": item["year"],
            "observed_months": item["observed_months"],
            "observed_total_kwh": item["total_observed_consumption_kwh"],
            "average_observed_month_kwh": (
                item["average_observed_monthly_consumption_kwh"]
            ),
            "complete_year": item["is_complete_year"],
        }
        for item in analysis["yearly_summaries"][-5:]
    ]

    safe_comparison = None
    if comparison is not None:
        safe_comparison = {
            "previous_period": comparison["previous_period"],
            "current_period": comparison["current_period"],
            "periods_consecutive": comparison["periods_consecutive"],
            "provider_status": comparison["provider_status"],
            "consumption_difference_kwh": (
                comparison["consumption_difference_kwh"]
            ),
            "consumption_percentage_change": (
                comparison["consumption_percentage_change"]
            ),
            "electricity_charges_difference": (
                comparison["electricity_charges_difference"]
            ),
            "total_payable_difference": comparison["total_payable_difference"],
        }

    safe_prediction = None
    if prediction is not None:
        safe_prediction = {
            "status": prediction["status"],
            "predicted_period": prediction["predicted_period"],
            "predicted_consumption_kwh": (
                prediction["predicted_consumption_kwh"]
            ),
            "historical_months_used": prediction["historical_months_used"][-3:],
        }

    recommendation_codes: list[dict[str, str]] = []
    for item in (
        recommendations["personalized_observations"]
        + recommendations["general_suggestions"]
    ):
        code = item["code"]
        if code in _RECOMMENDATION_CODES:
            recommendation_codes.append(
                {"kind": item["kind"], "code": code}
            )
        if len(recommendation_codes) == 5:
            break

    safe_future_estimate = None
    if isinstance(future_estimate, Mapping):
        allowed_amounts = (
            "units_consumed_kwh",
            "per_unit_rate",
            "electricity_charges",
            "fixed_charges",
            "taxes",
            "adjustments",
            "total_payable",
        )
        safe_future_estimate = {
            key: future_estimate[key]
            for key in allowed_amounts
            if key in future_estimate
        }
        optional_amounts_supplied = future_estimate.get(
            "optional_amounts_supplied"
        )
        if isinstance(optional_amounts_supplied, Mapping):
            safe_future_estimate["optional_amounts_supplied"] = {
                field_name: optional_amounts_supplied[field_name]
                for field_name in ("fixed_charges", "taxes", "adjustments")
                if field_name in optional_amounts_supplied
            }

    return HistoricalAssistantContext(
        monthly_observations=monthly_observations,
        monthly_summary=monthly_summary,
        yearly_summaries=yearly_summaries,
        bill_comparison=safe_comparison,
        prediction=safe_prediction,
        recommendations=recommendation_codes,
        future_bill_estimate=safe_future_estimate,
    )
