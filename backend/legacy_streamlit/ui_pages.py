"""Streamlit page renderers for WattWise."""

import hashlib
from collections.abc import Mapping, Sequence

import pandas as pd
import streamlit as st

from backend.agent.graph import invoke_wattwise_graph
from backend.services import bill_history, explainer
from backend.services.assistant_context import build_historical_assistant_context
from backend.services.bill_comparison import compare_bills
from backend.services.bill_reader import (
    MAX_FILE_SIZE_MB,
    BillReaderError,
    extract_bill_data,
    parse_confirmed_value,
)
from backend.services.calculator import calculate_bill
from backend.services.data_analyzer import analyze_consumption
from backend.services.future_bill import estimate_future_bill
from backend.services.pdf_report import PDFReportError, generate_pdf_report
from backend.services.predictor import MINIMUM_HISTORY_MONTHS, predict_next_month_consumption
from backend.services.recommendations import generate_recommendations

_CHART_COLORS = [
    "#2563EB",
    "#06B6D4",
    "#0F9D8A",
    "#8B5CF6",
    "#F59E0B",
]
_CHART_TEXT_COLOR = "#17243B"
_CHART_MUTED_COLOR = "#718096"
_CHART_GRID_COLOR = "#E2E8F0"


def _chart_category_axis() -> dict[str, object]:
    return {
        "type": "category",
        "axisLine": {"lineStyle": {"color": "#CBD5E1"}},
        "axisLabel": {"color": _CHART_MUTED_COLOR},
    }


def _chart_value_axis(name: str) -> dict[str, object]:
    return {
        "type": "value",
        "name": name,
        "axisLabel": {"color": _CHART_MUTED_COLOR},
        "nameTextStyle": {"color": _CHART_TEXT_COLOR},
        "splitLine": {
            "show": True,
            "lineStyle": {"color": _CHART_GRID_COLOR, "type": "dashed"},
        },
    }


def _chart_tooltip() -> dict[str, object]:
    return {
        "trigger": "axis",
        "axisPointer": {
            "type": "cross",
            "lineStyle": {"color": "#94A3B8", "type": "dashed"},
        },
        "backgroundColor": "#FFFFFF",
        "borderColor": "#CBD5E1",
        "textStyle": {"color": _CHART_TEXT_COLOR},
    }


def _chart_legend() -> dict[str, object]:
    return {
        "icon": "circle",
        "itemWidth": 8,
        "itemHeight": 8,
        "textStyle": {"color": _CHART_TEXT_COLOR},
    }


def _header(title: str, subtitle: str, icon: str) -> None:
    st.title(title, icon=icon)
    st.caption(subtitle)


def _load_history() -> list[dict[str, object]] | None:
    try:
        return bill_history.list_bill_records()
    except bill_history.BillHistoryError as error:
        st.error(f"Could not read local bill history: {error}")
        return None


def _prediction(
    records: Sequence[Mapping[str, object]] | None,
) -> dict[str, object] | None:
    if records is None:
        return None
    try:
        return predict_next_month_consumption(records)
    except (TypeError, ValueError) as error:
        st.error(f"Could not predict consumption from saved history: {error}")
        return None


def _comparison(
    records: Sequence[Mapping[str, object]] | None,
) -> dict[str, object] | None:
    if not records or len(records) < 2:
        return None
    ordered = sorted(records, key=lambda record: str(record["billing_period"]))
    ids = [int(record["id"]) for record in ordered]
    record_by_id = {int(record["id"]): record for record in ordered}
    current_id = st.session_state.get("bill_comparison_current")
    previous_id = st.session_state.get("bill_comparison_previous")
    if current_id not in ids:
        current_id = ids[-1]
    earlier_ids = ids[: ids.index(current_id)]
    if not earlier_ids:
        return None
    if previous_id not in earlier_ids:
        previous_id = earlier_ids[-1]
    try:
        return compare_bills(record_by_id[previous_id], record_by_id[current_id])
    except (TypeError, ValueError):
        return None


def render_bill_reader_page(show_header: bool = True) -> None:
    if show_header:
        _header(
            "Bill reader",
            "Upload a bill, review extracted fields, and confirm the values yourself.",
            ":material/receipt_long:",
        )
    st.caption(
        f"PDF, JPG, JPEG, or PNG · up to {MAX_FILE_SIZE_MB} MB · "
        "processed locally without uploading the bill to AI"
    )
    uploaded_file = st.file_uploader(
        "Upload an electricity bill",
        type=["pdf", "jpg", "jpeg", "png"],
        max_upload_size=MAX_FILE_SIZE_MB,
        key="bill_upload",
    )
    if uploaded_file is not None:
        file_bytes = uploaded_file.getvalue()
        upload_signature = hashlib.sha256(file_bytes).hexdigest()
        if st.session_state.get("bill_upload_signature") != upload_signature:
            st.session_state["bill_upload_signature"] = upload_signature
            st.session_state["bill_history_consent_revision"] += 1
            st.session_state.pop("last_calculation", None)
            st.session_state.pop("last_calculation_inputs", None)
            for key in (
                "calc_units",
                "calc_rate",
                "calc_fixed",
                "calc_taxes",
                "calc_adjustments",
            ):
                st.session_state[key] = None
            st.session_state["chat_messages"] = []
            st.session_state.pop("bill_reader_result", None)
            st.session_state.pop("confirmed_bill", None)
            st.session_state.pop("bill_fields_editor", None)
            st.session_state.pop("bill_fields_values", None)
            st.session_state.pop("extracted_bill_text", None)
            st.session_state.pop("confirm_bill_checkbox", None)

        if st.button(
            "Extract bill information",
            key="extract_bill",
            type="primary",
        ):
            try:
                st.session_state["bill_reader_result"] = extract_bill_data(
                    uploaded_file.name,
                    file_bytes,
                )
            except (BillReaderError, TypeError, ValueError) as error:
                st.session_state.pop("bill_reader_result", None)
                st.error(str(error))

    result = st.session_state.get("bill_reader_result")
    if result is None:
        if st.session_state.get("confirmed_bill"):
            st.success(
                "Confirmed values are preserved for this session. "
                "Save them from Bill history when ready."
            )
        return

    st.caption(
        f"Extraction method: {result['extraction_method']} · "
        f"Pages processed: {result['pages_processed']}"
    )
    for warning in result["warnings"]:
        st.warning(warning)

    with st.expander("Extracted text preview", expanded=False):
        st.text_area(
            "Text recognized from the uploaded bill",
            value=result["extracted_text"] or "No text was recognized.",
            height=240,
            disabled=True,
            key="extracted_bill_text",
        )

    st.subheader("Review and confirm extracted fields")
    st.caption(
        "Extracted values are suggestions, not verified facts. Edit incorrect "
        "values; blank fields remain missing unless you fill them in."
    )
    field_rows = [
        {
            "field_key": field_key,
            "Field": field_key.replace("_", " ").title(),
            "Value": "" if item["value"] is None else str(item["value"]),
            "Confidence": f"{item['confidence']:.0%}",
            "Verification": item["verification_status"],
        }
        for field_key, item in result["fields"].items()
    ]
    saved_editor_rows = st.session_state.get("bill_fields_values")
    if isinstance(saved_editor_rows, list) and len(saved_editor_rows) == len(field_rows):
        field_rows = saved_editor_rows
    with st.form("confirm_bill_values"):
        edited_fields = st.data_editor(
            pd.DataFrame(field_rows),
            key="bill_fields_editor",
            hide_index=True,
            num_rows="fixed",
            disabled=["field_key", "Field", "Confidence", "Verification"],
            column_config={
                "field_key": None,
                "Value": st.column_config.TextColumn("Value"),
            },
            alt="Extracted electricity bill fields for user review and editing",
        )
        st.session_state["bill_fields_values"] = edited_fields.to_dict(
            orient="records"
        )
        user_confirmed = st.checkbox(
            "I reviewed these values and confirm they reflect my bill.",
            key="confirm_bill_checkbox",
        )
        confirm_submitted = st.form_submit_button(
            "Confirm bill values",
            key="confirm_bill_values_submit",
        )

    if not confirm_submitted:
        return
    if not user_confirmed:
        st.error("Review the extracted values and confirm them before continuing.")
        return

    try:
        confirmed_fields: dict[str, dict[str, object]] = {}
        for row in edited_fields.to_dict(orient="records"):
            field_key = row["field_key"]
            value = parse_confirmed_value(field_key, row["Value"])
            confirmed_fields[field_key] = {
                **result["fields"][field_key],
                "value": value,
                "verification_status": (
                    "user_confirmed" if value is not None else "user_confirmed_missing"
                ),
            }
    except (TypeError, ValueError) as error:
        st.error(str(error))
        return

    st.session_state["bill_history_consent_revision"] += 1
    st.session_state["confirmed_bill"] = confirmed_fields
    st.session_state.pop("last_calculation", None)
    st.session_state.pop("last_calculation_inputs", None)
    st.session_state["chat_messages"] = []
    units = confirmed_fields["units_consumed_kwh"]["value"]
    charges = confirmed_fields["electricity_charges"]["value"]
    calculator_values = {
        "calc_units": units,
        "calc_rate": (
            charges / units
            if units is not None and units != 0 and charges is not None
            else None
        ),
        "calc_fixed": confirmed_fields["fixed_charges"]["value"],
        "calc_taxes": confirmed_fields["taxes"]["value"],
        "calc_adjustments": confirmed_fields["adjustments"]["value"],
    }
    for key, value in calculator_values.items():
        st.session_state[key] = value
    st.success(
        "Bill values confirmed. Available values are ready in Bill Calculator; "
        "review them before calculating."
    )


def render_calculator_page(show_header: bool = True) -> None:
    if show_header:
        _header(
            "Bill calculator",
            "Estimate a bill using the consumption and charges you provide.",
            ":material/calculate:",
        )
    st.warning(
        "This is an estimate, not an official utility bill. WattWise does not "
        "supply or assume electricity tariffs or tax rates."
    )
    confirmed_bill = st.session_state.get("confirmed_bill")
    if confirmed_bill:
        st.caption(
            "Available confirmed values from Bill Reader have been prefilled. "
            "Review them before calculating."
        )
    with st.form("bill_calculator"):
        st.subheader("Enter your bill values")
        left, right = st.columns(2)
        with left:
            units = st.number_input(
                "Units consumed (kWh)",
                min_value=0.0,
                step=1.0,
                help="Enter the consumption shown on your bill. Zero is allowed.",
                key="calc_units",
                persist_state="session",
            )
            rate = st.number_input(
                "Per-unit rate (your rate per kWh)",
                min_value=0.0,
                step=0.01,
                key="calc_rate",
                persist_state="session",
            )
            fixed = st.number_input(
                "Fixed charges (amount)",
                min_value=0.0,
                step=0.01,
                key="calc_fixed",
                persist_state="session",
            )
        with right:
            taxes = st.number_input(
                "Taxes (amount from your bill, not a percentage)",
                min_value=0.0,
                step=0.01,
                key="calc_taxes",
                persist_state="session",
            )
            adjustments = st.number_input(
                "Additional adjustments (negative values represent credits)",
                step=0.01,
                key="calc_adjustments",
                persist_state="session",
            )
        submitted = st.form_submit_button(
            "Calculate estimated bill",
            key="calculate_bill_submit",
            type="primary",
        )

    if submitted:
        try:
            bill = calculate_bill(
                units_consumed=units,
                per_unit_rate=rate,
                fixed_charges=fixed,
                taxes=taxes,
                adjustments=adjustments,
            )
        except (TypeError, ValueError) as error:
            st.error(str(error))
            return
        st.session_state["last_calculation"] = bill
        st.session_state["last_calculation_inputs"] = (
            units,
            rate,
            fixed,
            taxes,
            adjustments,
        )

    bill = st.session_state.get("last_calculation")
    if not isinstance(bill, dict):
        return
    with st.container(border=True):
        st.subheader("Bill breakdown")
        st.caption(
            f"{bill['units_consumed_kwh']:,.2f} kWh × "
            f"{bill['per_unit_rate']:,.4f} per kWh"
        )
        st.table(
            {
                "Bill component": [
                    "Electricity charges",
                    "Fixed charges",
                    "Taxes (amount supplied)",
                    "Additional adjustments",
                ],
                "Amount": [
                    f"{bill['electricity_charges']:,.2f}",
                    f"{bill['fixed_charges']:,.2f}",
                    f"{bill['taxes']:,.2f}",
                    f"{bill['adjustments']:,.2f}",
                ],
            },
            alt="Estimated electricity bill cost breakdown",
        )
        st.metric("Estimated total payable", f"{bill['total_payable']:,.2f}")
    st.caption("Amounts use the same currency as the values you entered.")


def render_history_page(show_header: bool = True) -> None:
    if show_header:
        _header(
            "Bill history",
            "Manage confirmed bills saved locally. Saving and deletion require your action.",
            ":material/history:",
        )
    st.caption(
        "WattWise stores confirmed provider, billing month, consumption, and "
        "available confirmed charge amounts. Bill files, raw OCR, source lines, "
        "meter readings, and personal account details are not stored."
    )
    confirmed_bill = st.session_state.get("confirmed_bill")
    consent_revision = st.session_state["bill_history_consent_revision"]
    save_consent = st.checkbox(
        "I consent to save the confirmed bill values locally.",
        key=f"bill_history_save_consent_{consent_revision}",
        persist_state="session",
    )
    if confirmed_bill is None:
        st.info("Confirm bill values in Bill Reader before saving a bill.")
    if st.button(
        "Save confirmed bill",
        key="save_confirmed_bill_history",
        disabled=confirmed_bill is None,
        type="primary",
    ):
        if not save_consent:
            st.error("Give consent before saving confirmed bill values.")
        else:
            try:
                bill_history.save_confirmed_bill(confirmed_bill)
            except (bill_history.BillHistoryError, TypeError, ValueError) as error:
                st.error(str(error))
            else:
                st.session_state["bill_history_consent_revision"] += 1
                st.success("Confirmed bill values were saved to local history.")

    records = _load_history()
    if records is None:
        return
    if not records:
        st.info("No bills have been saved yet. Confirm and save a bill to begin.")
        return

    selected_id = st.selectbox(
        "Choose a saved bill to delete",
        options=[int(record["id"]) for record in records],
        format_func=lambda record_id: next(
            f"{record['billing_period']} — {record['provider'] or 'Provider unavailable'}"
            for record in records
            if record["id"] == record_id
        ),
        key="bill_history_delete_record",
        persist_state="session",
    )
    if st.button("Request record deletion", key="request_bill_history_delete"):
        st.session_state["bill_history_pending_delete_id"] = selected_id
    pending_id = st.session_state.get("bill_history_pending_delete_id")
    if pending_id is not None:
        pending = next((record for record in records if record["id"] == pending_id), None)
        if pending is None:
            st.session_state.pop("bill_history_pending_delete_id", None)
            st.info("That saved bill is no longer available.")
        else:
            st.warning(
                f"Delete the saved bill for {pending['billing_period']}? "
                "This cannot be undone."
            )
            delete_column, cancel_column = st.columns(2)
            if delete_column.button("Confirm deletion", key="confirm_bill_history_delete"):
                try:
                    deleted = bill_history.delete_bill_record(int(pending_id))
                except bill_history.BillHistoryError as error:
                    st.error(str(error))
                else:
                    st.session_state.pop("bill_history_pending_delete_id", None)
                    st.success("Saved bill deleted." if deleted else "That saved bill was already deleted.")
                    records = [record for record in records if record["id"] != pending_id]
            if cancel_column.button("Cancel", key="cancel_bill_history_delete"):
                st.session_state.pop("bill_history_pending_delete_id", None)
    if records:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Billing period": record["billing_period"],
                        "Provider": record["provider"],
                        "Consumption (kWh)": record["units_consumed_kwh"],
                        "Electricity charges": record["electricity_charges"],
                        "Fixed charges": record["fixed_charges"],
                        "Taxes": record["taxes"],
                        "Adjustments": record["adjustments"],
                        "Total payable": record["total_payable"],
                    }
                    for record in records
                ]
            ),
            hide_index=True,
            alt="Saved confirmed electricity bills in billing-period order",
        )
    else:
        st.info("No bills have been saved yet. Confirm and save a bill to begin.")


def _show_dashboard_kpis(
    analytics: Mapping[str, object] | None,
) -> None:
    columns = st.columns(4, border=True)
    if analytics is None:
        values = (
            ("Total saved bills", "Unavailable"),
            ("Average monthly consumption", "Unavailable"),
            ("Highest consumption", "Unavailable"),
            ("Latest consumption", "Unavailable"),
        )
        for column, (label, value) in zip(columns, values):
            column.metric(label, value)
        return
    columns[0].metric("Total saved bills", str(analytics["total_saved_bills"]))
    average = analytics["average_monthly_consumption_kwh"]
    columns[1].metric(
        "Average monthly consumption",
        f"{average:,.2f} kWh" if average is not None else "Unavailable",
    )
    highest = analytics["highest_consumption"]
    columns[2].metric(
        "Highest consumption",
        f"{highest['units_consumed_kwh']:,.2f} kWh" if highest else "Unavailable",
        delta=highest["billing_period"] if highest else None,
        delta_color="off",
    )
    chronological = analytics["chronological_consumption"]
    latest = chronological[-1] if chronological else None
    columns[3].metric(
        "Latest consumption",
        f"{latest['units_consumed_kwh']:,.2f} kWh" if latest else "Unavailable",
        delta=latest["billing_period"] if latest else None,
        delta_color="off",
    )


def render_dashboard_page() -> None:
    _header(
        "Welcome to WattWise",
        "Understand Your Electricity. Predict Your Expenses. Make Smarter Decisions.",
        ":material/bolt:",
    )
    records = _load_history()
    analytics = analyze_consumption(records) if records is not None else None
    st.subheader("At a glance", icon=":material/dashboard:")
    _show_dashboard_kpis(analytics)
    if records is None:
        return
    if not records:
        st.info("Your overview will appear when you save confirmed bill history.")
        return

    st.subheader("Recent consumption")
    st.caption(
        "Latest observed bill periods only. Missing months remain gaps and are "
        "not shown as zero consumption."
    )
    trend = analytics["monthly_trend_data"][-6:]
    recent = pd.DataFrame(
        [
            {
                "Billing period": point["billing_period"],
                "Consumption (kWh)": point["units_consumed_kwh"],
                "Status": "Observed" if point["observed"] else "No saved record",
            }
            for point in trend
        ]
    )
    with st.container(border=True):
        st.echarts_chart(
            {
                "color": _CHART_COLORS,
                "tooltip": _chart_tooltip(),
                "dataset": {"source": recent},
                "xAxis": _chart_category_axis(),
                "yAxis": _chart_value_axis("kWh"),
                "series": [
                    {
                        "type": "line",
                        "connectNulls": False,
                        "showSymbol": True,
                        "symbol": "circle",
                        "symbolSize": 9,
                        "lineStyle": {"width": 3},
                        "itemStyle": {"borderColor": "#FFFFFF", "borderWidth": 2},
                        "encode": {
                            "x": "Billing period",
                            "y": "Consumption (kWh)",
                            "tooltip": ["Consumption (kWh)", "Status"],
                        },
                    }
                ],
            },
            alt="Recent confirmed consumption values with gaps where periods have no saved bill",
        )
    if analytics["missing_periods"]:
        st.info(
            "Missing periods in saved history: "
            + ", ".join(analytics["missing_periods"])
        )


def render_analytics_page(show_header: bool = True) -> None:
    if show_header:
        _header(
            "Consumption analytics",
            "Explore observed historical consumption. Missing periods are never filled.",
            ":material/analytics:",
        )
    records = _load_history()
    if records is None:
        return
    if not records:
        st.info("Save confirmed bill history to see consumption analytics.")
        return

    analytics = analyze_consumption(records)
    st.caption(analytics["history_status"])
    columns = st.columns(4, border=True)
    columns[0].metric("Saved months", str(analytics["months_with_consumption"]))
    average = analytics["average_monthly_consumption_kwh"]
    columns[1].metric(
        "Average monthly consumption",
        f"{average:,.2f} kWh" if average is not None else "Unavailable",
    )
    high = analytics["highest_consumption"]
    low = analytics["lowest_consumption"]
    columns[2].metric(
        "Highest consumption",
        f"{high['units_consumed_kwh']:,.2f} kWh" if high else "Unavailable",
        delta=high["billing_period"] if high else None,
        delta_color="off",
    )
    columns[3].metric(
        "Lowest consumption",
        f"{low['units_consumed_kwh']:,.2f} kWh" if low else "Unavailable",
        delta=low["billing_period"] if low else None,
        delta_color="off",
    )

    if analytics["missing_periods"]:
        st.info(
            "No values are inferred for missing months: "
            + ", ".join(analytics["missing_periods"])
            + ". Month-to-month changes include consecutive saved months only."
        )

    st.subheader("Monthly consumption trend (actual saved values)")
    monthly_data = pd.DataFrame(
        [
            {
                "Billing period": point["billing_period"],
                "Consumption (kWh)": point["units_consumed_kwh"],
                "Record status": "Observed" if point["observed"] else "No saved record",
            }
            for point in analytics["monthly_trend_data"]
        ]
    )
    with st.container(border=True):
        st.echarts_chart(
            {
                "color": _CHART_COLORS,
                "tooltip": _chart_tooltip(),
                "dataset": {"source": monthly_data},
                "xAxis": _chart_category_axis(),
                "yAxis": _chart_value_axis("kWh"),
                "dataZoom": [{"type": "inside"}, {"type": "slider"}],
                "series": [
                    {
                        "type": "line",
                        "connectNulls": False,
                        "showSymbol": True,
                        "symbol": "circle",
                        "symbolSize": 8,
                        "lineStyle": {"width": 3},
                        "itemStyle": {"borderColor": "#FFFFFF", "borderWidth": 2},
                        "encode": {
                            "x": "Billing period",
                            "y": "Consumption (kWh)",
                            "tooltip": ["Consumption (kWh)", "Record status"],
                        },
                    }
                ],
            },
            alt="Confirmed monthly consumption with unrecorded periods shown as gaps",
        )

    yearly = analytics["yearly_summaries"]
    st.subheader("Yearly consumption summary")
    st.caption(
        "Totals and averages use observed months only. Partial-year totals are "
        "not complete annual totals."
    )
    yearly_data = pd.DataFrame(
        [
            {
                "Year": (
                    f"{summary['year']} "
                    f"({'complete' if summary['is_complete_year'] else 'partial'})"
                ),
                "Observed total (kWh)": summary["total_observed_consumption_kwh"],
                "Observed months": f"{summary['observed_months']}/12",
                "Year status": summary["status"],
            }
            for summary in yearly
        ]
    )
    with st.container(border=True):
        st.echarts_chart(
            {
                "color": _CHART_COLORS,
                "tooltip": _chart_tooltip(),
                "dataset": {"source": yearly_data},
                "xAxis": _chart_category_axis(),
                "yAxis": _chart_value_axis("Observed kWh"),
                "series": [
                    {
                        "type": "bar",
                        "encode": {
                            "x": "Year",
                            "y": "Observed total (kWh)",
                            "tooltip": ["Observed months", "Year status"],
                        },
                    }
                ],
            },
            alt="Observed yearly consumption totals, with partial years labeled",
        )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Year": summary["year"],
                    "Observed months": f"{summary['observed_months']}/12",
                    "Observed total (kWh)": summary["total_observed_consumption_kwh"],
                    "Average per observed month (kWh)": summary[
                        "average_observed_monthly_consumption_kwh"
                    ],
                    "Highest month": (
                        f"{summary['highest_consumption']['billing_period']} — "
                        f"{summary['highest_consumption']['units_consumed_kwh']:,.2f} kWh"
                    ),
                    "Lowest month": (
                        f"{summary['lowest_consumption']['billing_period']} — "
                        f"{summary['lowest_consumption']['units_consumed_kwh']:,.2f} kWh"
                    ),
                    "Status": summary["status"],
                    "Unobserved months": ", ".join(summary["unobserved_periods"]),
                }
                for summary in yearly
            ]
        ),
        hide_index=True,
        alt="Yearly observed consumption totals, averages, high and low months, and completeness",
    )

    changes = analytics["month_to_month_changes"]
    st.subheader("Month-to-month changes")
    change_rows = [
        {
            "From period": change["from_period"],
            "To period": change["to_period"],
            "Change (kWh)": change["change_kwh"],
            "Change (%)": change["change_percent"],
        }
        for change in changes
    ]
    if change_rows:
        st.dataframe(
            pd.DataFrame(change_rows),
            hide_index=True,
            alt="Consumption changes between consecutive saved months",
        )
        percent_data = pd.DataFrame(
            [
                {
                    "Period comparison": f"{change['from_period']} to {change['to_period']}",
                    "Change (%)": change["change_percent"],
                }
                for change in changes
            ]
        )
        with st.container(border=True):
            st.echarts_chart(
                {
                    "color": _CHART_COLORS,
                    "tooltip": _chart_tooltip(),
                    "dataset": {"source": percent_data},
                    "xAxis": _chart_category_axis(),
                    "yAxis": _chart_value_axis("Change (%)"),
                    "series": [
                        {
                            "type": "bar",
                            "encode": {
                                "x": "Period comparison",
                                "y": "Change (%)",
                            },
                        }
                    ],
                },
                alt="Percentage consumption changes between consecutive saved months",
            )
        if any(change["change_percent"] is None for change in changes):
            st.caption(
                "Percentage change is unavailable when the previous month's "
                "consumption was zero."
            )
    else:
        st.info("No consecutive saved months are available for comparison.")

    st.subheader("Historical consumption comparison (actual values)")
    st.caption("Each line represents a year. Missing months remain gaps.")
    month_labels = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]
    series: list[dict[str, object]] = []
    columns_by_year: dict[str, str] = {}
    for summary in yearly:
        name = f"{summary['year']} ({'complete' if summary['is_complete_year'] else 'partial'})"
        columns_by_year[summary["year"]] = name
        series.append(
            {
                "name": name,
                "type": "line",
                "connectNulls": False,
                "showSymbol": True,
                "symbol": "circle",
                "symbolSize": 7,
                "lineStyle": {"width": 3},
                "itemStyle": {"borderColor": "#FFFFFF", "borderWidth": 2},
                "encode": {"x": "Month", "y": name},
            }
        )
    observed = {
        (point["billing_period"][:4], point["billing_period"][5:]): point[
            "units_consumed_kwh"
        ]
        for point in analytics["chronological_consumption"]
    }
    comparison_data = pd.DataFrame(
        [
            {
                "Month": label,
                **{
                    name: observed.get((year, f"{month:02d}"))
                    for year, name in columns_by_year.items()
                },
            }
            for month, label in enumerate(month_labels, start=1)
        ]
    )
    with st.container(border=True):
        st.echarts_chart(
            {
                "color": _CHART_COLORS,
                "tooltip": _chart_tooltip(),
                "legend": _chart_legend(),
                "dataset": {"source": comparison_data},
                "xAxis": _chart_category_axis(),
                "yAxis": _chart_value_axis("kWh"),
                "series": series,
            },
            alt="Comparison of actual saved monthly consumption across calendar years",
        )


def render_recommendations_page(show_header: bool = True) -> None:
    if show_header:
        _header(
            "Smart saving recommendations",
            "Personalized observations rely only on confirmed, saved consumption.",
            ":material/lightbulb:",
        )
    records = _load_history()
    if records is None:
        return
    recommendations = generate_recommendations(records)
    if recommendations["personalized_observations"]:
        st.subheader(
            "Observations from your confirmed history",
            icon=":material/trending_up:",
        )
        for item in recommendations["personalized_observations"]:
            with st.container(border=True):
                st.markdown(f"**{item['title']}**")
                st.write(item["message"])
                st.caption(item["reason"])
    else:
        st.info(recommendations["history_status"])

    st.subheader("General suggestions", icon=":material/tips_and_updates:")
    st.caption(
        "These are general ideas, not facts about your appliances or household. "
        "WattWise does not promise a specific amount of savings."
    )
    for item in recommendations["general_suggestions"]:
        with st.container(border=True):
            st.markdown(f"**{item['title']}**")
            st.write(item["message"])
            st.caption(item["reason"])


def render_comparison_page(show_header: bool = True) -> None:
    if show_header:
        _header(
            "Bill comparison",
            "Compare two confirmed saved bills. Missing charges remain unavailable.",
            ":material/compare_arrows:",
        )
    records = _load_history()
    if records is None:
        return
    if len(records) < 2:
        st.info("Save at least two confirmed bills to compare saved periods.")
        return

    ordered = sorted(records, key=lambda record: str(record["billing_period"]))
    record_ids = [int(record["id"]) for record in ordered]
    record_by_id = {int(record["id"]): record for record in ordered}

    def label(record_id: int) -> str:
        record = record_by_id[record_id]
        provider = record["provider"] or "Provider unavailable"
        return f"{record['billing_period']} — {provider}"

    current_id = st.selectbox(
        "Current saved bill",
        options=record_ids,
        index=len(record_ids) - 1,
        format_func=label,
        key="bill_comparison_current",
        persist_state="session",
    )
    previous_ids = record_ids[: record_ids.index(current_id)]
    if not previous_ids:
        st.info("Choose a current bill that has an earlier saved period.")
        return
    previous_id = st.selectbox(
        "Previous saved bill",
        options=previous_ids,
        index=len(previous_ids) - 1,
        format_func=label,
        key="bill_comparison_previous",
        persist_state="session",
    )
    try:
        comparison = compare_bills(
            record_by_id[previous_id],
            record_by_id[current_id],
        )
    except (TypeError, ValueError) as error:
        st.error(f"Could not compare the selected saved bills: {error}")
        return

    st.caption(
        f"Comparing {comparison['previous_period']} with "
        f"{comparison['current_period']}."
    )
    if not comparison["periods_consecutive"]:
        st.warning(
            "These billing periods are not consecutive; intervening months are "
            "not included in the comparison."
        )
    if comparison["provider_warning"]:
        st.warning(comparison["provider_warning"])
    percentage = comparison["consumption_percentage_change"]
    columns = st.columns(2, border=True)
    columns[0].metric(
        "Consumption difference",
        f"{comparison['consumption_difference_kwh']:+,.2f} kWh",
    )
    columns[1].metric(
        "Consumption percentage change",
        (
            f"{percentage:+,.2f}%"
            if percentage is not None
            else "Unavailable (previous value was zero)"
        ),
    )
    st.table(
        {
            "Comparison": [
                "Electricity charges difference",
                "Total bill difference",
            ],
            "Amount": [
                (
                    f"{comparison['electricity_charges_difference']:+,.2f}"
                    if comparison["electricity_charges_difference"] is not None
                    else "Unavailable (missing charge value)"
                ),
                (
                    f"{comparison['total_payable_difference']:+,.2f}"
                    if comparison["total_payable_difference"] is not None
                    else "Unavailable (missing bill total)"
                ),
            ],
        },
        alt="Differences in confirmed electricity charges and total bill between the selected saved periods",
    )


def render_prediction_page(show_header: bool = True) -> None:
    if show_header:
        _header(
            "Consumption prediction",
            "An estimate based only on confirmed, consecutive saved consumption.",
            ":material/query_stats:",
        )
    st.caption(
        "This predicts kWh, not a bill amount. It uses no GroqCloud request."
    )
    records = _load_history()
    prediction = _prediction(records)
    if prediction is None:
        return
    if prediction["status"] == "insufficient_records":
        needed = prediction["additional_records_needed"]
        consecutive_needed = prediction["additional_consecutive_months_needed"]
        st.info(
            f"{prediction['valid_months']} valid monthly records are available. "
            f"Save {needed} more "
            f"{'record' if needed == 1 else 'records'} to meet the minimum of "
            f"{MINIMUM_HISTORY_MONTHS}."
        )
        st.caption(
            f"The newest history also needs {consecutive_needed} additional "
            f"consecutive {'month' if consecutive_needed == 1 else 'months'} "
            "to form the prediction window."
        )
        return
    if prediction["status"] == "insufficient_consecutive_records":
        consecutive_needed = prediction["additional_consecutive_months_needed"]
        st.info(
            "There are at least three saved months, but the latest three periods "
            "are not consecutive. No prediction was generated."
        )
        st.caption(
            f"Add {consecutive_needed} consecutive "
            f"{'month' if consecutive_needed == 1 else 'months'} of saved records."
        )
        return
    predicted_value = prediction["predicted_consumption_kwh"]
    predicted_period = prediction["predicted_period"]
    if predicted_value is None or predicted_period is None:
        st.info("A prediction is unavailable for the selected history.")
        return

    with st.container(border=True):
        st.metric(
            "Estimated next-month electricity consumption",
            f"{predicted_value:,.2f} kWh",
            delta=predicted_period,
            delta_color="off",
        )
    st.caption(f"Estimated billing period: {predicted_period}")
    st.caption(prediction["method"])
    st.write(prediction["explanation"])
    st.warning(prediction["reliability_warning"])

    periods_used = prediction["historical_months_used"]
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Billing period": period,
                    "Confirmed consumption (kWh)": next(
                        float(record["units_consumed_kwh"])
                        for record in records
                        if record["billing_period"] == period
                    ),
                }
                for period in periods_used
            ]
        ),
        hide_index=True,
        alt="Three consecutive confirmed months used for the consumption estimate",
    )
    chart_data = pd.DataFrame(
        [
            {
                "Billing period": record["billing_period"],
                "Historical consumption (kWh)": record["units_consumed_kwh"],
                "Estimated next month (kWh)": None,
            }
            for record in records[-12:]
        ]
        + [
            {
                "Billing period": predicted_period,
                "Historical consumption (kWh)": None,
                "Estimated next month (kWh)": predicted_value,
            }
        ]
    )
    with st.container(border=True):
        st.echarts_chart(
            {
                "color": _CHART_COLORS,
                "legend": _chart_legend(),
                "tooltip": _chart_tooltip(),
                "dataset": {"source": chart_data},
                "xAxis": _chart_category_axis(),
                "yAxis": _chart_value_axis("kWh"),
                "series": [
                    {
                        "name": "Historical consumption",
                        "type": "bar",
                        "encode": {
                            "x": "Billing period",
                            "y": "Historical consumption (kWh)",
                        },
                    },
                    {
                        "name": "Estimated next month",
                        "type": "bar",
                        "encode": {
                            "x": "Billing period",
                            "y": "Estimated next month (kWh)",
                        },
                    },
                ],
            },
            alt="Confirmed historical consumption and estimated consumption for the next month",
        )
    st.caption("The estimate is not a guaranteed value; missing months are not filled.")


def render_future_bill_page(show_header: bool = True) -> None:
    if show_header:
        _header(
            "Future bill estimate",
            "Estimate a future bill using a consumption prediction and amounts you supply.",
            ":material/payments:",
        )
    records = _load_history()
    prediction = _prediction(records)
    if (
        prediction is None
        or prediction["status"] != "predicted"
        or prediction["predicted_consumption_kwh"] is None
    ):
        st.info(
            "A future bill estimate is unavailable. At least three recent "
            "consecutive confirmed monthly consumption records are required."
        )
        return

    predicted_period = prediction["predicted_period"]
    prediction_signature = (
        predicted_period,
        prediction["predicted_consumption_kwh"],
        tuple(prediction["historical_months_used"]),
    )
    if st.session_state.get("future_bill_form_period") != predicted_period:
        for key in (
            "future_bill_rate",
            "future_bill_fixed_charges",
            "future_bill_taxes",
            "future_bill_adjustments",
        ):
            st.session_state.pop(key, None)
        st.session_state["future_bill_form_period"] = predicted_period
        st.session_state.pop("future_bill_estimate", None)
        st.session_state.pop("future_bill_estimate_optional_inputs", None)
        st.session_state.pop("future_bill_estimate_signature", None)
    if st.session_state.get("future_bill_estimate_signature") != prediction_signature:
        st.session_state.pop("future_bill_estimate", None)
        st.session_state.pop("future_bill_estimate_optional_inputs", None)
        st.session_state.pop("future_bill_estimate_signature", None)

    st.caption(f"Predicted billing period: {predicted_period}")
    st.caption(
        "The per-unit rate is required. Fixed charges, taxes, and adjustments "
        "are optional manual amounts. Blank optional amounts are excluded; no "
        "tariff or tax rate is assumed. These values are not copied from saved bills."
    )
    with st.form("future_bill_estimate_form"):
        required_column, optional_column = st.columns([1, 2])
        with required_column:
            st.markdown("**Required**")
            rate = st.number_input(
                "Per-unit rate (amount per kWh)",
                min_value=0.0,
                value=None,
                step=0.01,
                placeholder="Enter your rate",
                help="WattWise does not supply or predict tariffs.",
                key="future_bill_rate",
                required=True,
                persist_state="session",
            )
        with optional_column:
            st.markdown("**Optional amounts**")
            fixed = st.number_input(
                "Fixed charges",
                min_value=0.0,
                value=None,
                step=0.01,
                placeholder="Leave blank if unknown",
                key="future_bill_fixed_charges",
                persist_state="session",
            )
            taxes = st.number_input(
                "Taxes (amount, not a rate)",
                min_value=0.0,
                value=None,
                step=0.01,
                placeholder="Leave blank if unknown",
                key="future_bill_taxes",
                persist_state="session",
            )
            adjustments = st.number_input(
                "Adjustments (negative values are credits)",
                value=None,
                step=0.01,
                placeholder="Leave blank if unknown",
                key="future_bill_adjustments",
                persist_state="session",
            )
        submitted = st.form_submit_button(
            "Estimate future bill",
            key="future_bill_estimate_submit",
            type="primary",
        )

    if submitted:
        st.session_state.pop("future_bill_estimate", None)
        st.session_state.pop("future_bill_estimate_optional_inputs", None)
        st.session_state.pop("future_bill_estimate_signature", None)
        try:
            estimate = estimate_future_bill(
                prediction,
                per_unit_rate=rate,
                fixed_charges=fixed,
                taxes=taxes,
                adjustments=adjustments,
            )
        except (TypeError, ValueError) as error:
            st.error(str(error))
        else:
            st.session_state["future_bill_estimate"] = estimate
            st.session_state["future_bill_estimate_optional_inputs"] = {
                "fixed_charges": fixed is not None,
                "taxes": taxes is not None,
                "adjustments": adjustments is not None,
            }
            st.session_state["future_bill_estimate_signature"] = prediction_signature

    estimate = st.session_state.get("future_bill_estimate")
    if isinstance(estimate, dict):
        with st.container(border=True):
            st.subheader("Estimated Future Electricity Bill")
            st.caption(
                "This is an estimate based on historical consumption and "
                "user-provided billing values. Actual bills may differ."
            )
            st.metric("Estimated total payable", f"{estimate['total_payable']:,.2f}")
            supplied = st.session_state.get("future_bill_estimate_optional_inputs", {})
            st.table(
                {
                    "Bill component": [
                        "Predicted consumption",
                        "Per-unit rate (user-provided)",
                        "Estimated energy charges",
                        "Fixed charges",
                        "Taxes",
                        "Adjustments",
                        "Estimated total payable",
                    ],
                    "Amount": [
                        f"{estimate['units_consumed_kwh']:,.2f} kWh",
                        f"{estimate['per_unit_rate']:,.4f} per kWh",
                        f"{estimate['electricity_charges']:,.2f}",
                        (
                            f"{estimate['fixed_charges']:,.2f}"
                            if supplied.get("fixed_charges")
                            else "Not supplied; excluded (0.00 included)"
                        ),
                        (
                            f"{estimate['taxes']:,.2f}"
                            if supplied.get("taxes")
                            else "Not supplied; excluded (0.00 included)"
                        ),
                        (
                            f"{estimate['adjustments']:,.2f}"
                            if supplied.get("adjustments")
                            else "Not supplied; excluded (0.00 included)"
                        ),
                        f"{estimate['total_payable']:,.2f}",
                    ],
                },
                alt="Future bill estimate using predicted consumption and only the values entered",
            )


def render_pdf_page() -> None:
    _header(
        "PDF reports",
        "Generate an in-memory report from confirmed history and available estimates.",
        ":material/picture_as_pdf:",
    )
    records = _load_history()
    if records is None:
        return
    if not records:
        st.info("Save a confirmed bill before generating a report.")
        return
    ordered = sorted(records, key=lambda record: str(record["billing_period"]))
    ids = [int(record["id"]) for record in ordered]
    by_id = {int(record["id"]): record for record in ordered}

    def label(record_id: int) -> str:
        record = by_id[record_id]
        return f"{record['billing_period']} — {record['provider'] or 'Provider unavailable'}"

    selected_id = st.selectbox(
        "Select the report billing period",
        options=ids,
        index=len(ids) - 1,
        format_func=label,
        key="pdf_report_billing_period",
        persist_state="session",
    )
    selected_bill = by_id[selected_id]
    st.caption(
        "The report is generated in memory from confirmed values. It excludes "
        "raw OCR, uploaded documents, account identifiers, and API credentials."
    )
    comparison = _comparison(records)
    prediction = _prediction(records)
    estimate = st.session_state.get("future_bill_estimate")
    optional_inputs = st.session_state.get("future_bill_estimate_optional_inputs")
    comparison_signature = (
        (comparison["previous_period"], comparison["current_period"])
        if comparison is not None
        else None
    )
    history_signature = tuple(
        (
            record["billing_period"],
            record["units_consumed_kwh"],
            record["provider"],
            record["electricity_charges"],
            record["total_payable"],
        )
        for record in ordered
    )
    signature = (
        selected_id,
        history_signature,
        comparison_signature,
        (
            prediction["predicted_period"],
            prediction["predicted_consumption_kwh"],
        )
        if prediction is not None
        else None,
        tuple(sorted(estimate.items())) if isinstance(estimate, dict) else None,
        tuple(sorted(optional_inputs.items()))
        if isinstance(optional_inputs, dict)
        else None,
    )
    if st.session_state.get("pdf_report_signature") != signature:
        st.session_state.pop("pdf_report_bytes", None)
        st.session_state.pop("pdf_report_signature", None)
    if st.button("Generate PDF report", key="generate_pdf_report", type="primary"):
        try:
            report_bytes = generate_pdf_report(
                selected_bill,
                ordered,
                comparison=comparison,
                prediction=prediction,
                future_estimate=estimate if isinstance(estimate, dict) else None,
                future_estimate_optional_inputs=(
                    optional_inputs if isinstance(optional_inputs, dict) else None
                ),
            )
        except (PDFReportError, TypeError, ValueError) as error:
            st.error(f"Could not generate the PDF report: {error}")
        else:
            st.session_state["pdf_report_bytes"] = report_bytes
            st.session_state["pdf_report_signature"] = signature
    report_bytes = st.session_state.get("pdf_report_bytes")
    if isinstance(report_bytes, bytes):
        st.download_button(
            "Download PDF report",
            data=report_bytes,
            file_name=f"wattwise-report-{selected_bill['billing_period']}.pdf",
            mime="application/pdf",
            key="download_pdf_report",
            type="primary",
        )


def render_floating_assistant() -> None:
    if not st.session_state.get("assistant_panel_open", False):
        with st.container(key="wattwise-ai-launcher"):
            if st.button(
                " ",
                key="open_assistant_panel",
                icon=":material/chat:",
                type="primary",
                help="Open the WattWise assistant",
            ):
                st.session_state["assistant_panel_open"] = True
                st.rerun()
        return

    with st.container(key="wattwise-ai-panel"):
        title_column, close_column = st.columns([5, 1])
        title_column.subheader("WattWise assistant", divider=False)
        if close_column.button(
            "Close",
            key="close_assistant_panel",
            icon=":material/close:",
            help="Minimize the assistant",
        ):
            st.session_state["assistant_panel_open"] = False
            st.rerun()

        st.caption("Ask about electricity bills and your WattWise insights.")
        st.caption(
            "On submission, your message, up to 20 chat messages, and only "
            "user-confirmed bill values or a current Python calculation may be "
            "sent to GroqCloud. Uploaded files, raw OCR, source lines, account "
            "identifiers, and API keys are never sent."
        )
        st.caption(
            "If you opt in, the added history context is limited to aggregate "
            "consumption analytics, comparison differences, prediction summaries, "
            "and allowlisted recommendation codes; it excludes provider names "
            "and full database records."
        )
        consent = st.checkbox(
            "Also include a sanitized summary of my saved history and insights.",
            key="assistant_historical_context_consent",
            persist_state="session",
            help=(
                "When enabled, WattWise may send aggregate consumption analytics, "
                "comparison differences, predictions, and allowlisted "
                "recommendation codes. Off by default."
            ),
        )
        records = _load_history()
        recommendations = (
            generate_recommendations(records) if records is not None else None
        )
        comparison = _comparison(records)
        prediction = _prediction(records)
        estimate = st.session_state.get("future_bill_estimate")
        assistant_estimate = None
        if isinstance(estimate, dict):
            assistant_estimate = {
                **estimate,
                "optional_amounts_supplied": (
                    st.session_state.get("future_bill_estimate_optional_inputs") or {}
                ),
            }
        context = None
        if consent and records is not None and recommendations is not None:
            try:
                context = build_historical_assistant_context(
                    analyze_consumption(records),
                    recommendations,
                    comparison=comparison,
                    prediction=prediction,
                    future_estimate=assistant_estimate,
                )
            except (TypeError, ValueError) as error:
                st.error(f"Could not prepare the sanitized history summary: {error}")

        controls = st.columns([1, 3])
        if controls[0].button(
            "Clear chat",
            key="clear_assistant_chat",
            icon=":material/delete:",
        ):
            st.session_state["chat_messages"] = []
            st.rerun()
        messages = st.session_state["chat_messages"]
        st.info("Hello! Ask me about your electricity bills or energy insights.")
        for message in messages:
            role = message.get("role")
            content = message.get("content")
            if role not in {"user", "assistant"} or not isinstance(content, str):
                continue
            with st.chat_message(role):
                if message.get("is_error"):
                    st.error(content)
                else:
                    st.markdown(content)

        with st.form("assistant_chat_form", clear_on_submit=True):
            prompt = st.text_input(
                "Message WattWise",
                key="assistant_chat_prompt",
                placeholder="Ask an electricity question",
            )
            submitted = st.form_submit_button(
                "Send",
                key="send_assistant_message",
                icon=":material/send:",
                type="primary",
                width="stretch",
            )
        if not submitted or not prompt.strip():
            return

        history = [
            message
            for message in messages
            if consent or not message.get("historical_context_used", False)
        ][-20:]
        messages.append({"role": "user", "content": prompt.strip()})
        active_calculation = st.session_state.get("last_calculation")
        current_inputs = tuple(
            st.session_state.get(key)
            for key in (
                "calc_units",
                "calc_rate",
                "calc_fixed",
                "calc_taxes",
                "calc_adjustments",
            )
        )
        if st.session_state.get("last_calculation_inputs") != current_inputs:
            active_calculation = None
        try:
            result = invoke_wattwise_graph(
                {
                    "question": prompt.strip(),
                    "conversation_history": history,
                    "confirmed_bill": st.session_state.get("confirmed_bill"),
                    "calculator_result": active_calculation,
                    "historical_context_consent": consent,
                    "historical_context": context if consent else None,
                }
            )
            answer = result.get("answer", "")
            if not isinstance(answer, str) or not answer:
                raise explainer.AssistantResponseError(
                    "WattWise could not produce a response. Please try again."
                )
            is_error = bool(result.get("error"))
            if is_error:
                answer = result["error"]
            messages.append(
                {
                    "role": "assistant",
                    "content": answer,
                    "is_error": is_error,
                    "historical_context_used": consent and context is not None,
                }
            )
        except explainer.AssistantError as error:
            messages.append(
                {
                    "role": "assistant",
                    "content": str(error),
                    "is_error": True,
                }
            )
        st.rerun()


def render_bill_management_page() -> None:
    _header(
        "Bill Management",
        "Read, calculate, save, and compare your electricity bills.",
        ":material/receipt_long:",
    )
    reader_tab, calculator_tab, history_tab, comparison_tab = st.tabs(
        ["Bill Reader", "Bill Calculator", "Bill History", "Bill Comparison"]
    )
    with reader_tab:
        render_bill_reader_page(show_header=False)
    with calculator_tab:
        render_calculator_page(show_header=False)
    with history_tab:
        render_history_page(show_header=False)
    with comparison_tab:
        render_comparison_page(show_header=False)


def render_insights_page() -> None:
    _header(
        "Insights",
        "Explore historical usage, recommendations, and estimates.",
        ":material/analytics:",
    )
    analytics_tab, recommendations_tab, prediction_tab, estimate_tab = st.tabs(
        [
            "Analytics",
            "Recommendations",
            "Consumption Prediction",
            "Future Bill Estimate",
        ]
    )
    with analytics_tab:
        render_analytics_page(show_header=False)
    with recommendations_tab:
        render_recommendations_page(show_header=False)
    with prediction_tab:
        render_prediction_page(show_header=False)
    with estimate_tab:
        render_future_bill_page(show_header=False)
