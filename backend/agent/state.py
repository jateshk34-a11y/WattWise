"""Shared typed state for the request-scoped WattWise LangGraph workflow."""

from pathlib import Path
from typing import Literal, NotRequired, TypedDict


Intent = Literal[
    "bill_analysis",
    "calculation",
    "energy_recommendations",
    "usage_analysis",
    "future_estimate",
    "general_electricity",
    "general_question",
]


class AgentState(TypedDict):
    """Data passed between graph nodes; no state is persisted between requests."""

    question: NotRequired[str]
    conversation_history: NotRequired[list[dict[str, object]]]
    intent: NotRequired[Intent]
    route: NotRequired[Intent]
    connection_id: NotRequired[int | None]
    database_path: NotRequired[Path | str | None]
    confirmed_bill_consent: NotRequired[bool]
    historical_context_consent: NotRequired[bool]
    confirmed_bill: NotRequired[dict[str, dict[str, object]] | None]
    confirmed_history: NotRequired[list[dict[str, object]] | None]
    calculator_inputs: NotRequired[dict[str, object] | None]
    calculator_result: NotRequired[dict[str, object] | None]
    historical_context: NotRequired[dict[str, object] | None]
    tool_result: NotRequired[dict[str, object] | None]
    missing_information: NotRequired[list[str]]
    answer: NotRequired[str]
    error: NotRequired[str | None]
