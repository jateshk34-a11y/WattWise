"""Shared typed state for the WattWise workflow."""

from typing import Literal, NotRequired, TypedDict


Intent = Literal[
    "bill_explanation",
    "calculation",
    "ocr_bill_question",
    "general_electricity",
    "general_question",
]


class AgentState(TypedDict):
    """Values passed between workflow nodes; optional inputs are validated at entry."""

    question: NotRequired[str]
    conversation_history: NotRequired[list[dict[str, object]]]
    intent: NotRequired[Intent]
    confirmed_bill: NotRequired[dict[str, dict[str, object]] | None]
    calculator_inputs: NotRequired[dict[str, object] | None]
    calculator_result: NotRequired[dict[str, object] | None]
    historical_context_consent: NotRequired[bool]
    historical_context: NotRequired[dict[str, object] | None]
    tool_result: NotRequired[dict[str, object] | None]
    answer: NotRequired[str]
    error: NotRequired[str | None]
