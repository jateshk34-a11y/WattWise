"""LangGraph supervisor and specialized assistant agents for WattWise."""

from __future__ import annotations

import json
import operator
import re
import uuid
from collections.abc import Mapping
from typing import Annotated, Literal, NotRequired, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import create_react_agent
from pydantic import BaseModel, Field

from backend.services.bill_comparison import compare_bills
from backend.services.bill_history import list_bill_records
from backend.services.calculator import calculate_bill
from backend.services.data_analyzer import analyze_consumption
from backend.services.future_bill import estimate_future_bill
from backend.services.predictor import predict_next_month_consumption
from backend.services.recommendations import generate_recommendations
from backend.utils.config import load_groq_settings
from langchain_groq import ChatGroq


AssistantAgent = Literal["bill_analysis", "energy_insights"]


class AssistantWorkflowError(RuntimeError):
    """Safe assistant failure carrying only actual, non-sensitive workflow metadata."""

    def __init__(self, thread_id: str, selected_agent: str | None, executed_tools: list[str]):
        super().__init__("The selected assistant workflow could not complete.")
        self.thread_id = thread_id
        self.selected_agent = selected_agent
        self.executed_tools = executed_tools


class RoutingDecision(BaseModel):
    """Structured result returned by the central supervisor model."""

    agent: AssistantAgent
    rationale: str = Field(max_length=240)


class AssistantState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    selected_agent: NotRequired[str]
    executed_tools: Annotated[list[str], operator.add]
    workflow_status: NotRequired[str]
    answer: NotRequired[str]
    error: NotRequired[str | None]


_SENSITIVE_LABEL_VALUE = re.compile(
    r"(?i)\b(?:consumer|account|contract|reference|customer|meter)\s*(?:no\.?|number|id|#)?\s*[:#-]?\s*[A-Z0-9][A-Z0-9-]{2,}"
)
_LONG_DIGITS = re.compile(r"(?<!\d)\d{5,}(?!\d)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")


def _redact_identifier(match: re.Match[str]) -> str:
    return "[redacted identifier]" if any(char.isdigit() for char in match.group(0)) else match.group(0)


def sanitize_question(question: str) -> str:
    """Redact common bill identifiers before they enter persistent chat memory."""
    question = _EMAIL.sub("[redacted email]", question)
    question = _SENSITIVE_LABEL_VALUE.sub(_redact_identifier, question)
    return _LONG_DIGITS.sub("[redacted number]", question)


def _safe_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _model():
    settings = load_groq_settings()
    return ChatGroq(model=settings.model, api_key=settings.api_key, temperature=0)


def build_tools(
    agent: AssistantAgent,
    *,
    connection_id: int | None,
    historical_consent: bool,
    confirmed_bill: Mapping[str, object] | None,
    bill_consent: bool,
    calculation_inputs: Mapping[str, object] | None,
    database_path,
) -> list[StructuredTool]:
    """Create real LangChain tools bound to existing deterministic services."""
    tools: list[StructuredTool] = []

    if agent == "bill_analysis":
        def calculator_tool(
            units_consumed_kwh: float,
            per_unit_rate: float,
            fixed_charges: float = 0,
            taxes: float = 0,
            adjustments: float = 0,
        ) -> dict[str, float]:
            return calculate_bill(
                units_consumed=units_consumed_kwh,
                per_unit_rate=per_unit_rate,
                fixed_charges=fixed_charges,
                taxes=taxes,
                adjustments=adjustments,
            )
        tools.append(StructuredTool.from_function(
            calculator_tool, name="calculate_bill", description=(
                "Calculate an electricity bill using user-supplied values. Uses WattWise's exact calculator; never assume rates or charges."
            ),
        ))

        def latest_confirmed_bill() -> dict[str, object] | str:
            if not bill_consent or not confirmed_bill:
                return "No confirmed bill details were shared for this request. Ask the user to enable bill sharing."
            return {key: value for key, value in confirmed_bill.items() if key in {
                "provider", "billing_month", "units_consumed_kwh", "electricity_charges",
                "fixed_charges", "taxes", "adjustments", "total_payable",
            }}
        tools.append(StructuredTool.from_function(
            latest_confirmed_bill, name="get_latest_confirmed_bill", description=(
                "Return only user-confirmed fields from the current bill when bill-sharing consent was given. No account identifiers are returned."
            ),
        ))

        def compare_saved_bills(previous_period: str, current_period: str) -> dict[str, object] | str:
            if not historical_consent:
                return "Bill history was not shared. Ask the user to enable history consent before comparing saved bills."
            if connection_id is None:
                return "Select a connection before querying saved bills."
            records = list_bill_records(database_path, connection_id=connection_id)
            by_period = {str(item.get("billing_period")): item for item in records}
            if previous_period not in by_period or current_period not in by_period:
                return "One or both requested confirmed bill periods were not found for the selected connection."
            return dict(compare_bills(by_period[previous_period], by_period[current_period]))
        tools.append(StructuredTool.from_function(
            compare_saved_bills, name="compare_saved_bills", description=(
                "Compare two saved, user-confirmed bills for the selected connection by billing month (YYYY-MM). Requires history consent."
            ),
        ))

        def analyze_saved_usage() -> dict[str, object] | str:
            if not historical_consent:
                return "Bill history was not shared. Ask the user to enable history consent before analyzing usage."
            if connection_id is None:
                return "Select a connection before querying saved usage."
            analysis = analyze_consumption(list_bill_records(database_path, connection_id=connection_id))
            return {
                "total_saved_bills": analysis["total_saved_bills"],
                "months_with_consumption": analysis["months_with_consumption"],
                "average_monthly_consumption_kwh": analysis["average_monthly_consumption_kwh"],
                "highest_consumption": analysis["highest_consumption"],
                "lowest_consumption": analysis["lowest_consumption"],
                "monthly_summaries": analysis["monthly_summaries"][-12:],
                "history_status": analysis["history_status"],
            }
        tools.append(StructuredTool.from_function(
            analyze_saved_usage, name="analyze_saved_usage", description=(
                "Analyze confirmed usage records for the selected connection. Requires history consent; returns no bill or connection identifiers."
            ),
        ))
        if calculation_inputs:
            def calculate_user_inputs() -> dict[str, object]:
                return calculate_bill(
                    units_consumed=calculation_inputs.get("units_consumed_kwh"),
                    per_unit_rate=calculation_inputs.get("per_unit_rate"),
                    fixed_charges=calculation_inputs.get("fixed_charges", 0),
                    taxes=calculation_inputs.get("taxes", 0),
                    adjustments=calculation_inputs.get("adjustments", 0),
                )
            tools.append(StructuredTool.from_function(
                calculate_user_inputs, name="calculate_submitted_values", description=(
                    "Calculate the exact numbers supplied by the user in the calculator using the WattWise bill calculation service."
                ),
            ))

    else:
        def recommendations_tool() -> dict[str, object] | str:
            if not historical_consent:
                return "Bill history was not shared. Ask the user to enable history consent for personalized insights."
            if connection_id is None:
                return "Select a connection before requesting personalized insights."
            return dict(generate_recommendations(list_bill_records(database_path, connection_id=connection_id)))
        tools.append(StructuredTool.from_function(
            recommendations_tool, name="get_energy_recommendations", description=(
                "Generate energy-saving observations using the existing deterministic recommendations service. Requires history consent."
            ),
        ))

        def predict_usage() -> dict[str, object] | str:
            if not historical_consent:
                return "Bill history was not shared. Ask the user to enable history consent before predicting consumption."
            if connection_id is None:
                return "Select a connection before predicting consumption."
            prediction = predict_next_month_consumption(list_bill_records(database_path, connection_id=connection_id))
            return {key: prediction[key] for key in (
                "status", "predicted_period", "predicted_consumption_kwh", "historical_months_used",
                "explanation", "reliability_warning",
            )}
        tools.append(StructuredTool.from_function(
            predict_usage, name="predict_consumption", description=(
                "Estimate next month's electricity use using WattWise's three-consecutive-month predictor. Requires history consent."
            ),
        ))

        def estimate_usage_bill(
            per_unit_rate: float,
            fixed_charges: float | None = None,
            taxes: float | None = None,
            adjustments: float | None = None,
        ) -> dict[str, object] | str:
            if not historical_consent:
                return "Bill history was not shared. Ask the user to enable history consent before making a personalized estimate."
            if connection_id is None:
                return "Select a connection before estimating a future bill."
            prediction = predict_next_month_consumption(list_bill_records(database_path, connection_id=connection_id))
            if prediction["status"] != "predicted":
                return {"status": prediction["status"], "explanation": prediction["explanation"]}
            estimate = estimate_future_bill(
                prediction, per_unit_rate=per_unit_rate,
                fixed_charges=fixed_charges, taxes=taxes, adjustments=adjustments,
            )
            return {"prediction": prediction, "estimate": estimate}
        tools.append(StructuredTool.from_function(
            estimate_usage_bill, name="estimate_future_bill", description=(
                "Estimate future charges using the existing consumption predictor and bill calculator. The user must provide the per-unit rate; never invent a tariff. Requires history consent."
            ),
        ))
    return tools


def _agent_prompt(name: str, context: Mapping[str, object]) -> str:
    consent = {
        "bill_details_consent": bool(context.get("bill_consent")),
        "history_consent": bool(context.get("historical_consent")),
    }
    return (
        f"You are WattWise's {name} specialized agent. Answer in the language used by the user's latest message (English, Urdu script, or Roman Urdu). "
        "For any bill values, saved-history facts, calculations, comparisons, recommendations, or predictions, call the relevant bound tool before answering. "
        "The tool result is the only source for those facts; do not answer from conversation text or request metadata when a tool can verify them. "
        "Repeat numeric results as returned by tools. Do not do mental arithmetic or derive ratios, percentages, daily averages, cost-per-unit values, or other new figures. "
        "Do not cite national or household averages, typical consumption, taxes, rates, tariffs, savings amounts, utility rules, or billing rules unless the user or a tool explicitly supplied that exact information. "
        "Do not infer a household profile, appliance usage, cause of a consumption change, tariff eligibility, tax treatment, or available utility plan. "
        "Use prior assistant messages only as conversation context, never as evidence for bill or energy facts; verify factual claims with current tool output. "
        "Clearly separate general suggestions from personalized observations. If the available data cannot support a requested conclusion, state what is unavailable. "
        "Predictions and future bill calculations are estimates, not guaranteed future amounts. State the user-provided assumptions and preserve the tool's estimate label. "
        "Never invent tariffs, taxes, bill data, or tool activity. If information is missing or consent is absent, explain that clearly. "
        "Do not request or reveal consumer/account/reference identifiers. Raw OCR is never available to you. "
        "Prefer a concise answer with a short heading and a few bullets; use a table only when it improves comparison. "
        f"Request-scoped consent: {_safe_json(consent)}. No bill values or history records are included in this prompt; retrieve them through tools."
    )


def build_supervisor_graph(
    checkpointer: BaseCheckpointSaver,
    *,
    model=None,
    connection_id: int | None = None,
    historical_consent: bool = False,
    confirmed_bill: Mapping[str, object] | None = None,
    bill_consent: bool = False,
    calculation_inputs: Mapping[str, object] | None = None,
    database_path=None,
):
    """Build a LangGraph supervisor and its two tool-using specialist subgraphs."""
    model = model or _model()
    context = {
        "confirmed_bill": confirmed_bill if bill_consent else None,
        "bill_consent": bill_consent,
        "historical_consent": historical_consent,
        "calculation_inputs": calculation_inputs,
    }
    tools = {
        "bill_analysis": build_tools(
            "bill_analysis", connection_id=connection_id,
            historical_consent=historical_consent, confirmed_bill=confirmed_bill,
            bill_consent=bill_consent, calculation_inputs=calculation_inputs,
            database_path=database_path,
        ),
        "energy_insights": build_tools(
            "energy_insights", connection_id=connection_id,
            historical_consent=historical_consent, confirmed_bill=confirmed_bill,
            bill_consent=bill_consent, calculation_inputs=calculation_inputs,
            database_path=database_path,
        ),
    }
    bill_agent = create_react_agent(
        model, tools["bill_analysis"], prompt=_agent_prompt("Bill Analysis Agent", context),
    )
    insights_agent = create_react_agent(
        model, tools["energy_insights"], prompt=_agent_prompt("Energy Insights Agent", context),
    )

    def supervise(state: AssistantState) -> dict[str, object]:
        messages = state.get("messages", [])
        recent = messages[-12:]
        decision_model = model.with_structured_output(RoutingDecision)
        decision = decision_model.invoke([
            SystemMessage(content=(
                "You are the central WattWise Supervisor. Understand the latest user request, select exactly one specialist, and let it perform the work. "
                "Choose bill_analysis for a current/saved bill, explanation, calculation, comparison, or history query. "
                "Choose energy_insights for saving advice, consumption trends/predictions, or future-bill estimates. "
                "Do not answer the user or perform calculations yourself. The specialists have tools and must report unavailable data honestly."
            )),
            *recent,
        ])
        return {"selected_agent": decision.agent, "workflow_status": "routed"}

    def after_agent(state: AssistantState) -> dict[str, object]:
        messages = state.get("messages", [])
        latest_user_index = max(
            (index for index, item in enumerate(messages) if isinstance(item, HumanMessage)),
            default=-1,
        )
        current_messages = messages[latest_user_index + 1:]
        answer = next((item.content for item in reversed(current_messages) if isinstance(item, AIMessage) and isinstance(item.content, str) and item.content.strip()), "")
        tool_names = list(dict.fromkeys(item.name for item in current_messages if isinstance(item, ToolMessage) and item.name))
        tool_failed = any(isinstance(item, ToolMessage) and getattr(item, "status", None) == "error" for item in current_messages)
        latest_question = next(
            (item.content for item in reversed(messages) if isinstance(item, HumanMessage)), ""
        )
        needs_tool = isinstance(latest_question, str) and bool(re.search(
            r"\b(bill|saved|history|usage|consumption|units?|kwh|amount|payable|compare|trend|recommend|saving|reduce|predict|forecast|estimate|charges?|tax|tariff|rate)\b",
            latest_question,
            re.IGNORECASE,
        ))
        if answer and needs_tool and not tool_names and not tool_failed:
            answer = (
                "I couldn't verify that from the current bill or history tools, so I can't provide a personalized result. "
                "Please confirm the relevant bill or enable the matching consent and try again."
            )
            status = "partial"
        else:
            status = "partial" if answer and tool_failed else "completed" if answer else "failed"
        return {
            "answer": answer,
            "workflow_status": status,
            "executed_tools": tool_names,
            "error": ("A relevant tool did not run; no personalized result was provided."
                      if answer and needs_tool and not tool_names and not tool_failed
                      else "One or more selected-agent tools failed." if tool_failed else None)
            if answer else "The selected agent returned no response.",
        }

    builder = StateGraph(AssistantState)
    builder.add_node("supervisor", supervise)
    builder.add_node("bill_analysis_agent", bill_agent)
    builder.add_node("energy_insights_agent", insights_agent)
    builder.add_node("collect_result", after_agent)
    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        lambda state: "bill_analysis_agent" if state.get("selected_agent") == "bill_analysis" else "energy_insights_agent",
        {"bill_analysis_agent": "bill_analysis_agent", "energy_insights_agent": "energy_insights_agent"},
    )
    builder.add_edge("bill_analysis_agent", "collect_result")
    builder.add_edge("energy_insights_agent", "collect_result")
    builder.add_edge("collect_result", END)
    return builder.compile(checkpointer=checkpointer)


def execute_assistant_request(
    checkpointer: BaseCheckpointSaver,
    *,
    question: str,
    thread_id: str,
    connection_id: int | None,
    historical_consent: bool,
    confirmed_bill: Mapping[str, object] | None,
    bill_consent: bool,
    calculation_inputs: Mapping[str, object] | None,
    database_path,
    model=None,
    conversation_history: list[Mapping[str, object]] | None = None,
) -> dict[str, object]:
    """Invoke one request and return actual routing/tool metadata."""
    parsed = uuid.UUID(thread_id)
    if parsed.version != 4:
        raise ValueError("Conversation thread ID must be a UUID version 4.")
    safe_question = sanitize_question(question)
    if not safe_question.strip():
        raise ValueError("Enter a question for WattWise.")
    graph = build_supervisor_graph(
        checkpointer, model=model, connection_id=connection_id,
        historical_consent=historical_consent, confirmed_bill=confirmed_bill,
        bill_consent=bill_consent, calculation_inputs=calculation_inputs,
        database_path=database_path,
    )
    config = {"configurable": {"thread_id": str(parsed)}, "recursion_limit": 15}
    previous = graph.get_state(config).values
    previous_message_count = len(previous.get("messages", []))
    input_messages: list[AnyMessage] = []
    if not previous:
        # Backward compatibility for older clients. The new client continues from the checkpoint.
        for item in conversation_history or []:
            role = item.get("role")
            content = item.get("content")
            if role not in {"user", "assistant"} or not isinstance(content, str):
                continue
            safe_content = sanitize_question(content)
            input_messages.append(
                HumanMessage(content=safe_content)
                if role == "user"
                else AIMessage(content=safe_content)
            )
    input_messages.append(HumanMessage(content=safe_question))
    try:
        result = graph.invoke(
            {"messages": input_messages, "executed_tools": []},
            config=config,
        )
    except Exception as exc:
        failed_state = graph.get_state(config).values
        current_messages = failed_state.get("messages", [])[previous_message_count:]
        executed = list(dict.fromkeys(
            item.name for item in current_messages
            if isinstance(item, ToolMessage) and item.name
        ))
        raise AssistantWorkflowError(
            str(parsed), failed_state.get("selected_agent"), executed,
        ) from exc
    current_messages = result.get("messages", [])[previous_message_count:]
    current_tools = [
        item.name
        for item in current_messages
        if isinstance(item, ToolMessage)
        and item.name
    ]
    return {
        "answer": result.get("answer", ""),
        "selected_agent": result.get("selected_agent"),
        "executed_tools": list(dict.fromkeys(current_tools)),
        "workflow_status": result.get("workflow_status", "failed"),
        "thread_id": str(parsed),
        "error": result.get("error"),
    }
