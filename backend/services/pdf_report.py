"""In-memory PDF reports built from confirmed and allowlisted bill summaries."""

from collections.abc import Mapping, Sequence
from datetime import date
from io import BytesIO
import math
import textwrap
from typing import TypedDict

from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

from backend.services.bill_comparison import BillComparison, compare_bills
from backend.services.data_analyzer import ConsumptionAnalysis, analyze_consumption
from backend.services.future_bill import estimate_future_bill
from backend.services.predictor import (
    ConsumptionPrediction,
    predict_next_month_consumption,
)
from backend.services.recommendations import RecommendationAnalysis, generate_recommendations
from backend.services.validators import (
    are_consecutive_billing_periods,
    billing_period_index,
    next_billing_period,
    validate_billing_period,
    validate_numeric_value,
)


class PDFReportError(ValueError):
    """Raised when sanitized report data is invalid or incomplete."""


class _SavedBill(TypedDict):
    billing_period: str
    units_consumed_kwh: float
    provider: str | None
    electricity_charges: float | None
    total_payable: float | None


_FUTURE_ESTIMATE_FIELDS = (
    "units_consumed_kwh",
    "per_unit_rate",
    "electricity_charges",
    "fixed_charges",
    "taxes",
    "adjustments",
    "total_payable",
)
_OPTIONAL_ESTIMATE_FIELDS = ("fixed_charges", "taxes", "adjustments")


def _saved_bill(record: Mapping[str, object]) -> _SavedBill:
    if (
        "verification_status" in record
        and record.get("verification_status") != "user_confirmed"
    ):
        raise PDFReportError("PDF reports require confirmed saved bill values.")
    period = validate_billing_period(record.get("billing_period"))
    units = validate_numeric_value(
        "Units consumed (kWh)",
        record.get("units_consumed_kwh"),
        required=True,
    )
    if units is None:
        raise PDFReportError("Confirmed consumption is required for the report.")

    provider = record.get("provider")
    if provider is not None and not isinstance(provider, str):
        raise PDFReportError("Electricity provider must be text.")
    safe_provider = provider.strip() if isinstance(provider, str) else None
    if not safe_provider:
        safe_provider = None

    optional_values: dict[str, float | None] = {}
    for field_name in ("electricity_charges", "total_payable"):
        optional_values[field_name] = validate_numeric_value(
            field_name.replace("_", " "),
            record.get(field_name),
        )
    return _SavedBill(
        billing_period=period,
        units_consumed_kwh=units,
        provider=safe_provider,
        electricity_charges=optional_values["electricity_charges"],
        total_payable=optional_values["total_payable"],
    )


def _safe_comparison(value: Mapping[str, object] | None) -> BillComparison | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise PDFReportError("Bill comparison summary is invalid.")
    previous_period = validate_billing_period(value.get("previous_period"))
    current_period = validate_billing_period(value.get("current_period"))
    consecutive = value.get("periods_consecutive")
    provider_status = value.get("provider_status")
    if (
        not isinstance(consecutive, bool)
        or not isinstance(provider_status, str)
        or provider_status not in {"same", "different", "unknown"}
    ):
        raise PDFReportError("Bill comparison status is invalid.")
    if billing_period_index(current_period) <= billing_period_index(previous_period):
        raise PDFReportError("Bill comparison periods are out of order.")
    if consecutive != are_consecutive_billing_periods(
        previous_period,
        current_period,
    ):
        raise PDFReportError("Bill comparison period status is inconsistent.")

    def amount(field_name: str, *, required: bool = False) -> float | None:
        return validate_numeric_value(
            field_name.replace("_", " "),
            value.get(field_name),
            required=required,
            allow_negative=True,
        )

    return BillComparison(
        previous_period=previous_period,
        current_period=current_period,
        periods_consecutive=consecutive,
        previous_provider=None,
        current_provider=None,
        provider_status=provider_status,
        provider_warning=None,
        consumption_difference_kwh=amount(
            "consumption_difference_kwh",
            required=True,
        ),
        consumption_percentage_change=amount(
            "consumption_percentage_change",
        ),
        electricity_charges_difference=amount(
            "electricity_charges_difference",
        ),
        total_payable_difference=amount("total_payable_difference"),
    )


def _safe_prediction(
    value: Mapping[str, object] | None,
) -> ConsumptionPrediction | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise PDFReportError("Consumption prediction summary is invalid.")
    status = value.get("status")
    if not isinstance(status, str) or status not in {
        "predicted",
        "insufficient_records",
        "insufficient_consecutive_records",
    }:
        raise PDFReportError("Consumption prediction status is invalid.")
    predicted_period = value.get("predicted_period")
    if predicted_period is not None:
        predicted_period = validate_billing_period(predicted_period)
    predicted_consumption = validate_numeric_value(
        "Predicted consumption (kWh)",
        value.get("predicted_consumption_kwh"),
    )
    source_months = value.get("historical_months_used", [])
    if not isinstance(source_months, (list, tuple)):
        raise PDFReportError("Prediction source months are invalid.")
    safe_months = [
        validate_billing_period(period) for period in source_months[-3:]
    ]
    if status == "predicted" and (
        predicted_period is None
        or predicted_consumption is None
        or len(safe_months) != 3
        or not all(
            are_consecutive_billing_periods(first, second)
            for first, second in zip(safe_months, safe_months[1:])
        )
        or predicted_period != next_billing_period(safe_months[-1])
    ):
        raise PDFReportError("A predicted report value is incomplete.")
    return ConsumptionPrediction(
        status=status,
        valid_months=len(safe_months),
        additional_records_needed=0,
        additional_consecutive_months_needed=0,
        predicted_period=predicted_period,
        predicted_consumption_kwh=predicted_consumption,
        historical_months_used=safe_months,
        method="Mean of the latest three consecutive confirmed months.",
        explanation="",
        reliability_warning=(
            "This is an estimate based on limited history, not a guarantee."
        ),
    )


def _safe_future_estimate(
    value: Mapping[str, object] | None,
) -> dict[str, float] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise PDFReportError("Future bill estimate summary is invalid.")
    result: dict[str, float] = {}
    for field_name in _FUTURE_ESTIMATE_FIELDS:
        if field_name not in value:
            continue
        amount = validate_numeric_value(
            field_name.replace("_", " "),
            value[field_name],
            required=True,
            allow_negative=field_name == "adjustments",
        )
        if amount is None:
            raise PDFReportError("Future bill estimate contains a missing amount.")
        result[field_name] = amount
    if not result:
        raise PDFReportError("Future bill estimate contains no reportable amounts.")
    if set(result) != set(_FUTURE_ESTIMATE_FIELDS):
        raise PDFReportError("Future bill estimate is incomplete.")
    return result


def _safe_optional_input_flags(
    value: Mapping[str, object] | None,
) -> dict[str, bool]:
    if value is not None and not isinstance(value, Mapping):
        raise PDFReportError("Future bill optional input status is invalid.")
    flags: dict[str, bool] = {}
    for field_name in _OPTIONAL_ESTIMATE_FIELDS:
        supplied = value.get(field_name, False) if value is not None else False
        if not isinstance(supplied, bool):
            raise PDFReportError("Future bill optional input status is invalid.")
        flags[field_name] = supplied
    return flags


def _report_lines(
    report_date: date,
    selected_bill: _SavedBill,
    analysis: ConsumptionAnalysis,
    comparison: BillComparison | None,
    prediction: ConsumptionPrediction | None,
    recommendations: RecommendationAnalysis,
    future_estimate: dict[str, float] | None,
    optional_input_flags: dict[str, bool],
    connection_name: str | None = None,
) -> list[tuple[bool, str]]:
    lines: list[tuple[bool, str]] = [
        (False, f"Report date: {report_date.isoformat()}"),
        (True, "Selected confirmed bill"),
        (
            False,
            f"Billing period: {selected_bill['billing_period']}",
        ),
        (
            False,
            f"Confirmed consumption: {selected_bill['units_consumed_kwh']:,.2f} kWh",
        ),
        (True, "Monthly analytics"),
        (
            False,
            f"Observed saved months: {analysis['months_with_consumption']}",
        ),
        (
            False,
            (
                "Average consumption per observed month: "
                f"{analysis['average_monthly_consumption_kwh']:,.2f} kWh"
                if analysis["average_monthly_consumption_kwh"] is not None
                else "Average consumption: unavailable"
            ),
        ),
        (
            False,
            (
                f"Highest observed month: "
                f"{analysis['highest_consumption']['billing_period']} — "
                f"{analysis['highest_consumption']['units_consumed_kwh']:,.2f} kWh"
                if analysis["highest_consumption"] is not None
                else "Highest observed month: unavailable"
            ),
        ),
        (
            False,
            (
                f"Lowest observed month: "
                f"{analysis['lowest_consumption']['billing_period']} — "
                f"{analysis['lowest_consumption']['units_consumed_kwh']:,.2f} kWh"
                if analysis["lowest_consumption"] is not None
                else "Lowest observed month: unavailable"
            ),
        ),
        (
            False,
            (
                "Unobserved periods between saved records: "
                + (", ".join(analysis["missing_periods"]) or "none identified")
            ),
        ),
    ]
    if connection_name:
        lines.insert(2, (False, f"Electricity connection: {connection_name}"))

    lines.append((True, "Confirmed monthly consumption details"))
    for month in analysis["monthly_summaries"]:
        delta = month["change_from_previous_kwh"]
        percentage = month["change_from_previous_percent"]
        if delta is None:
            change_text = "change unavailable (no consecutive prior period)"
        elif percentage is None:
            change_text = (
                f"change {delta:+,.2f} kWh; percentage unavailable because "
                "previous consumption was zero"
            )
        else:
            change_text = f"change {delta:+,.2f} kWh ({percentage:+,.2f}%)"
        lines.append(
            (
                False,
                f"{month['billing_period']}: "
                f"{month['units_consumed_kwh']:,.2f} kWh; {change_text}.",
            )
        )

    lines.append((True, "Yearly analytics (observed values only)"))
    for year in analysis["yearly_summaries"]:
        year_status = (
            "complete"
            if year["is_complete_year"]
            else f"partial ({year['observed_months']}/12 months)"
        )
        lines.append(
            (
                False,
                (
                    f"{year['year']} ({year_status}): "
                    f"{year['total_observed_consumption_kwh']:,.2f} kWh observed; "
                    f"{year['average_observed_monthly_consumption_kwh']:,.2f} kWh "
                    "per observed month; "
                    f"unobserved months: "
                    f"{', '.join(year['unobserved_periods']) or 'none'}."
                ),
            )
        )

    if comparison is not None:
        lines.extend(
            [
                (True, "Saved bill comparison"),
                (
                    False,
                    (
                        f"Previous period {comparison['previous_period']} versus "
                        f"current period {comparison['current_period']}."
                    ),
                ),
                (
                    False,
                    (
                        "Periods are consecutive."
                        if comparison["periods_consecutive"]
                        else "Periods are not consecutive; intervening months were not compared."
                    ),
                ),
                (
                    False,
                    (
                        "Provider names differ; amount differences may reflect "
                        "different tariffs or bill structures."
                        if comparison["provider_status"] == "different"
                        else (
                            "Provider match could not be verified."
                            if comparison["provider_status"] == "unknown"
                            else "Provider names match."
                        )
                    ),
                ),
                (
                    False,
                    (
                        "Consumption difference: "
                        f"{comparison['consumption_difference_kwh']:,.2f} kWh; "
                        "percentage change: "
                        f"{comparison['consumption_percentage_change']:,.2f}%."
                        if comparison["consumption_percentage_change"] is not None
                        else (
                            "Consumption difference: "
                            f"{comparison['consumption_difference_kwh']:,.2f} kWh; "
                            "percentage change unavailable because the previous "
                            "consumption was zero."
                        )
                    ),
                ),
                (
                    False,
                    (
                        "Electricity charge difference: "
                        f"{comparison['electricity_charges_difference']:,.2f}"
                        if comparison["electricity_charges_difference"] is not None
                        else "Electricity charge difference: unavailable."
                    ),
                ),
                (
                    False,
                    (
                        "Total payable difference: "
                        f"{comparison['total_payable_difference']:,.2f}"
                        if comparison["total_payable_difference"] is not None
                        else "Total payable difference: unavailable."
                    ),
                ),
            ]
        )
    else:
        lines.extend(
            [
                (True, "Saved bill comparison"),
                (False, "No earlier saved bill is available for comparison."),
            ]
        )

    if prediction is not None and prediction["status"] == "predicted":
        lines.extend(
            [
                (True, "Consumption prediction (estimate)"),
                (
                    False,
                    (
                        f"Estimated {prediction['predicted_period']} consumption: "
                        f"{prediction['predicted_consumption_kwh']:,.2f} kWh."
                    ),
                ),
                (
                    False,
                    "Method: mean of the three latest consecutive saved months "
                    f"({', '.join(prediction['historical_months_used'])}).",
                ),
                (False, prediction["reliability_warning"]),
            ]
        )
    else:
        lines.extend(
            [
                (True, "Consumption prediction"),
                (
                    False,
                    "No prediction is available; at least three latest consecutive "
                    "confirmed months are required.",
                ),
            ]
        )

    if future_estimate is not None:
        lines.extend(
            [
                (True, "Estimated Future Electricity Bill"),
                (False, "This is an estimate using user-provided billing values."),
            ]
        )
        amount_labels = {
            "units_consumed_kwh": ("Predicted consumption", "kWh"),
            "per_unit_rate": ("User-provided per-unit rate", "per kWh"),
            "electricity_charges": ("Estimated energy charges", ""),
            "fixed_charges": ("Fixed charges", ""),
            "taxes": ("Taxes", ""),
            "adjustments": ("Adjustments", ""),
            "total_payable": ("Estimated total payable", ""),
        }
        for field_name, (label, suffix) in amount_labels.items():
            if field_name in future_estimate:
                if field_name in optional_input_flags:
                    if not optional_input_flags[field_name]:
                        lines.append(
                            (
                                False,
                                f"{label}: not supplied; excluded (0.00 included).",
                            )
                        )
                        continue
                    label = f"User-provided {label.lower()}"
                lines.append(
                    (
                        False,
                        f"{label}: {future_estimate[field_name]:,.2f} {suffix}".strip(),
                    )
                )
        lines.append(
            (
                False,
                "Actual bills may differ because tariffs, taxes, adjustments, and "
                "usage can change.",
            )
        )
        lines.append(
            (
                False,
                "Blank optional charges or adjustments are excluded as 0.00; "
                "this does not confirm that no charge applies.",
            )
        )

    lines.append((True, "Smart saving recommendations"))
    for recommendation in recommendations["personalized_observations"]:
        lines.append((False, recommendation["message"]))
        lines.append((False, recommendation["reason"]))
    if not recommendations["personalized_observations"]:
        lines.append((False, recommendations["history_status"]))
    for recommendation in recommendations["general_suggestions"]:
        lines.append(
            (
                False,
                f"General suggestion: {recommendation['message']} "
                f"{recommendation['reason']}",
            )
        )

    lines.extend(
        [
            (True, "Limitations"),
            (
                False,
                "Only confirmed saved values are included. Missing periods are not "
                "filled. Historical patterns do not guarantee future usage; "
                "partial-year totals are not full-year totals.",
            ),
        ]
    )
    return lines


def _append_text_pages(
    pdf: PdfPages,
    lines: list[tuple[bool, str]],
    report_date: date,
) -> None:
    page_lines: list[tuple[bool, str]] = []
    for is_heading, text in lines:
        wrapped = textwrap.wrap(text, width=92) or [""]
        page_lines.extend((is_heading, line) for line in wrapped)

    page_size = 30
    for page_index, start in enumerate(range(0, len(page_lines), page_size), start=1):
        figure = Figure(figsize=(8.27, 11.69))
        figure.text(
            0.08,
            0.955,
            "WattWise | Electricity use report",
            fontsize=19,
            weight="bold",
        )
        figure.text(
            0.08,
            0.925,
            (
                f"Generated {report_date.isoformat()}"
                if page_index == 1
                else "Report continuation"
            ),
            fontsize=9,
            color="#555555",
        )
        y = 0.875
        for is_heading, text in page_lines[start : start + page_size]:
            figure.text(
                0.08,
                y,
                text,
                fontsize=11 if is_heading else 9.5,
                weight="bold" if is_heading else "normal",
                wrap=True,
            )
            y -= 0.026 if is_heading else 0.023
        figure.text(
            0.08,
            0.035,
            "Generated locally by WattWise. This report is not an official utility bill.",
            fontsize=8,
            color="#555555",
        )
        pdf.savefig(figure)
        figure.clear()


def _append_chart_page(
    pdf: PdfPages,
    analysis: ConsumptionAnalysis,
) -> None:
    figure = Figure(figsize=(8.27, 11.69))
    figure.text(
        0.08,
        0.96,
        "Historical consumption charts",
        fontsize=17,
        weight="bold",
    )
    monthly_axis = figure.add_subplot(2, 1, 1)
    monthly = analysis["monthly_trend_data"][-24:]
    if monthly:
        labels = [point["billing_period"] for point in monthly]
        values = [
            (
                float(point["units_consumed_kwh"])
                if point["units_consumed_kwh"] is not None
                else math.nan
            )
            for point in monthly
        ]
        monthly_axis.plot(range(len(labels)), values, marker="o")
        tick_interval = max(1, len(labels) // 10)
        ticks = list(range(0, len(labels), tick_interval))
        if ticks[-1] != len(labels) - 1:
            ticks.append(len(labels) - 1)
        monthly_axis.set_xticks(ticks, [labels[index] for index in ticks], rotation=35)
        monthly_axis.set_ylabel("Confirmed consumption (kWh)")
        monthly_axis.set_title(
            "Monthly confirmed consumption (latest 24 periods; gaps are blank)"
        )
        monthly_axis.grid(axis="y", alpha=0.25)
    else:
        monthly_axis.text(0.5, 0.5, "No saved monthly values", ha="center")
        monthly_axis.set_axis_off()

    yearly_axis = figure.add_subplot(2, 1, 2)
    yearly = analysis["yearly_summaries"][-12:]
    if yearly:
        year_labels = [
            f"{item['year']}\n"
            f"{'complete' if item['is_complete_year'] else 'partial'}"
            for item in yearly
        ]
        totals = [
            item["total_observed_consumption_kwh"]
            for item in yearly
        ]
        yearly_axis.bar(range(len(year_labels)), totals)
        yearly_axis.set_xticks(range(len(year_labels)), year_labels)
        yearly_axis.set_ylabel("Observed total (kWh)")
        yearly_axis.set_title(
            "Yearly observed totals (partial years include observed months only)"
        )
        yearly_axis.grid(axis="y", alpha=0.25)
    else:
        yearly_axis.text(0.5, 0.5, "No saved yearly values", ha="center")
        yearly_axis.set_axis_off()
    figure.tight_layout(rect=(0.07, 0.06, 0.95, 0.93))
    pdf.savefig(figure)
    figure.clear()


def generate_pdf_report(
    selected_bill: Mapping[str, object],
    confirmed_history: Sequence[Mapping[str, object]],
    *,
    comparison: Mapping[str, object] | None = None,
    prediction: Mapping[str, object] | None = None,
    future_estimate: Mapping[str, object] | None = None,
    future_estimate_optional_inputs: Mapping[str, object] | None = None,
    report_date: date | None = None,
    connection_name: str | None = None,
) -> bytes:
    """Generate an ephemeral PDF from confirmed values and sanitized summaries."""
    if not isinstance(selected_bill, Mapping):
        raise TypeError("A selected saved bill is required.")
    if not isinstance(confirmed_history, (list, tuple)):
        raise TypeError("Confirmed bill history must be a sequence.")
    selected = _saved_bill(selected_bill)
    safe_history = [_saved_bill(record) for record in confirmed_history]
    analysis = analyze_consumption(
        [
            {
                "billing_period": record["billing_period"],
                "units_consumed_kwh": record["units_consumed_kwh"],
            }
            for record in safe_history
        ]
    )
    selected_history_value = next(
        (
            point["units_consumed_kwh"]
            for point in analysis["chronological_consumption"]
            if point["billing_period"] == selected["billing_period"]
        ),
        None,
    )
    if selected_history_value != selected["units_consumed_kwh"]:
        raise PDFReportError(
            "The selected bill must match a confirmed record in saved history."
        )

    safe_comparison_input = _safe_comparison(comparison)
    if safe_comparison_input is None:
        safe_comparison = None
    else:
        records_by_period = {
            record["billing_period"]: record for record in safe_history
        }
        try:
            previous = records_by_period[
                safe_comparison_input["previous_period"]
            ]
            current = records_by_period[
                safe_comparison_input["current_period"]
            ]
        except KeyError as error:
            raise PDFReportError(
                "Compared bills must be present in confirmed history."
            ) from error
        safe_comparison = compare_bills(previous, current)

    calculated_prediction = predict_next_month_consumption(
        [
            {
                "billing_period": record["billing_period"],
                "units_consumed_kwh": record["units_consumed_kwh"],
            }
            for record in safe_history
        ]
    )
    provided_prediction = _safe_prediction(prediction)
    if provided_prediction is not None and (
        provided_prediction["status"] != calculated_prediction["status"]
        or provided_prediction["predicted_period"]
        != calculated_prediction["predicted_period"]
        or provided_prediction["predicted_consumption_kwh"]
        != calculated_prediction["predicted_consumption_kwh"]
        or provided_prediction["historical_months_used"]
        != calculated_prediction["historical_months_used"]
    ):
        raise PDFReportError(
            "The supplied prediction does not match confirmed saved history."
        )
    safe_prediction = calculated_prediction
    safe_estimate = _safe_future_estimate(future_estimate)
    optional_input_flags = _safe_optional_input_flags(
        future_estimate_optional_inputs
    )
    if safe_estimate is not None:
        if safe_prediction["status"] != "predicted":
            raise PDFReportError(
                "A future bill estimate requires a confirmed-history prediction."
            )
        recomputed_estimate = estimate_future_bill(
            safe_prediction,
            per_unit_rate=safe_estimate["per_unit_rate"],
            fixed_charges=safe_estimate["fixed_charges"],
            taxes=safe_estimate["taxes"],
            adjustments=safe_estimate["adjustments"],
        )
        if any(
            not optional_input_flags[field_name]
            and safe_estimate[field_name] != 0
            for field_name in _OPTIONAL_ESTIMATE_FIELDS
        ):
            raise PDFReportError(
                "An optional charge amount is present without user input."
            )
        if any(
            not math.isclose(
                recomputed_estimate[field_name],
                safe_estimate[field_name],
                rel_tol=1e-9,
                abs_tol=0.005,
            )
            for field_name in _FUTURE_ESTIMATE_FIELDS
        ):
            raise PDFReportError(
                "The future bill estimate does not match its saved inputs."
            )
    recommendations = generate_recommendations(
        [
            {
                "billing_period": record["billing_period"],
                "units_consumed_kwh": record["units_consumed_kwh"],
            }
            for record in safe_history
        ]
    )
    generated_date = report_date or date.today()
    if not isinstance(generated_date, date):
        raise TypeError("Report date must be a date.")

    buffer = BytesIO()
    with PdfPages(buffer) as pdf:
        metadata = pdf.infodict()
        metadata["Title"] = "WattWise electricity use report"
        metadata["Author"] = "WattWise"
        _append_text_pages(
            pdf,
            _report_lines(
                generated_date,
                selected,
                analysis,
                safe_comparison,
                safe_prediction,
                recommendations,
                safe_estimate,
                optional_input_flags,
                connection_name,
            ),
            generated_date,
        )
        _append_chart_page(pdf, analysis)
    return buffer.getvalue()
