"""Native Python workflow for WattWise assistant requests."""

from collections.abc import Callable
from typing import cast

from backend.agent.nodes import (
    bill_explanation_node,
    calculation_node,
    classify_intent_node,
    confirmed_bill_context_node,
    general_electricity_node,
    general_question_node,
    input_node,
    response_node,
)
from backend.agent.state import AgentState, Intent


WorkflowNode = Callable[[AgentState], dict[str, object]]
Workflow = Callable[[AgentState], AgentState]

_ROUTE_BY_INTENT: dict[Intent, WorkflowNode] = {
    "bill_explanation": bill_explanation_node,
    "calculation": calculation_node,
    "ocr_bill_question": confirmed_bill_context_node,
    "general_electricity": general_electricity_node,
    "general_question": general_question_node,
}


def _merge_state(state: AgentState, update: dict[str, object]) -> AgentState:
    merged: dict[str, object] = {**state, **update}
    return cast(AgentState, merged)


def _run_workflow(state: AgentState) -> AgentState:
    current = _merge_state(state, input_node(state))
    current = _merge_state(current, classify_intent_node(current))

    intent = current.get("intent", "general_question")
    route_node = _ROUTE_BY_INTENT.get(intent, general_question_node)
    current = _merge_state(current, route_node(current))
    return _merge_state(current, response_node(current))


def build_workflow() -> Workflow:
    """Return the deterministic native-Python request workflow."""
    return _run_workflow


_WORKFLOW = build_workflow()


def invoke_wattwise_graph(state: AgentState) -> AgentState:
    """Run input validation, one conditional route, and response generation."""
    return _WORKFLOW(state)
