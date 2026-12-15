"""Deterministic, history-based consumption observations and general tips."""

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Literal, TypedDict

from backend.services.data_analyzer import ConsumptionPoint, analyze_consumption
from backend.services.validators import are_consecutive_billing_periods


class Recommendation(TypedDict):
    kind: Literal["personalized", "general"]
    code: str
    title: str
    message: str
    reason: str


class RecommendationAnalysis(TypedDict):
    personalized_observations: list[Recommendation]
    general_suggestions: list[Recommendation]
    history_status: str


_GENERAL_SUGGESTIONS: tuple[Recommendation, ...] = (
    {
        "kind": "general",
        "code": "switch_off_unused",
        "title": "Review avoidable electricity use",
        "message": (
            "When practical, switch off lights and equipment that are not in use."
        ),
        "reason": (
            "This is general guidance; WattWise has no information about your "
            "appliances or household routines."
        ),
    },
    {
        "kind": "general",
        "code": "review_usage_habits",
        "title": "Check usage habits",
        "message": (
            "Consider reviewing when electricity is used and whether any "
            "routine can be adjusted."
        ),
        "reason": (
            "This suggestion is not based on an assumed appliance, tariff, or "
            "specific household detail."
        ),
    },
)


def _last_consecutive_points(
    points: list[ConsumptionPoint],
    count: int,
) -> list[ConsumptionPoint] | None:
    if len(points) < count:
        return None
    selected = points[-count:]
    if all(
        are_consecutive_billing_periods(
            first["billing_period"],
            second["billing_period"],
        )
        for first, second in zip(selected, selected[1:])
    ):
        return selected
    return None


def generate_recommendations(
    records: Sequence[Mapping[str, object]],
) -> RecommendationAnalysis:
    """Create personalized observations only from consecutive confirmed months."""
    analysis = analyze_consumption(records)
    points = analysis["chronological_consumption"]
    personalized: list[Recommendation] = []
    latest_pair = _last_consecutive_points(points, 2)

    if latest_pair is not None:
        previous, current = latest_pair
        previous_value = Decimal(str(previous["units_consumed_kwh"]))
        current_value = Decimal(str(current["units_consumed_kwh"]))
        difference = current_value - previous_value
        if difference != 0:
            direction = "increased" if difference > 0 else "decreased"
            personalized.append(
                Recommendation(
                    kind="personalized",
                    code=(
                        "recent_usage_increase"
                        if difference > 0
                        else "recent_usage_decrease"
                    ),
                    title=f"Recent usage {direction}",
                    message=(
                        f"Confirmed consumption {direction} by "
                        f"{abs(float(difference)):,.2f} kWh from "
                        f"{previous['billing_period']} to {current['billing_period']}."
                    ),
                    reason=(
                        "This compares two consecutive saved months and does "
                        "not identify the cause of the change."
                    ),
                )
            )

    recent_window = _last_consecutive_points(points, 4)
    if recent_window is not None:
        baseline_points = recent_window[:3]
        latest = recent_window[-1]
        baseline = sum(
            (
                Decimal(str(point["units_consumed_kwh"]))
                for point in baseline_points
            ),
            Decimal(0),
        ) / Decimal(3)
        latest_value = Decimal(str(latest["units_consumed_kwh"]))
        if latest_value > baseline:
            personalized.append(
                Recommendation(
                    kind="personalized",
                    code="above_recent_baseline",
                    title="Above your recent consumption baseline",
                    message=(
                        f"{latest['billing_period']} usage was "
                        f"{float(latest_value):,.2f} kWh, above the "
                        f"{float(baseline):,.2f} kWh average of the preceding "
                        "three consecutive saved months."
                    ),
                    reason=(
                        "This is a comparison with your own saved history, "
                        "not an external or government threshold."
                    ),
                )
            )

    if not points:
        history_status = (
            "No confirmed saved consumption is available for personalized "
            "observations."
        )
    elif latest_pair is None:
        history_status = (
            "The latest saved months are not consecutive; no month-to-month "
            "personalized alert was generated."
        )
    elif recent_window is None:
        history_status = (
            "A four-month consecutive window is required for comparison with "
            "a three-month personal baseline."
        )
    else:
        history_status = (
            "Personalized observations use only the latest consecutive saved "
            "months shown in each explanation."
        )

    return RecommendationAnalysis(
        personalized_observations=personalized,
        general_suggestions=list(_GENERAL_SUGGESTIONS),
        history_status=history_status,
    )
