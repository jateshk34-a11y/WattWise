"""LangGraph workflow for request-scoped WattWise assistant conversations."""

from langgraph.graph import END, START, StateGraph

from backend.agent.nodes import (
    bill_analysis_node,
    calculation_node,
    classify_intent_node,
    energy_recommendations_node,
    future_estimate_node,
    general_electricity_node,
    general_question_node,
    input_node,
    intent_router_node,
    response_node,
    usage_analysis_node,
)
from backend.agent.state import AgentState, Intent


_ROUTE_TO_NODE: dict[Intent, str] = {
    "bill_analysis": "bill_analysis",
    "calculation": "calculation",
    "energy_recommendations": "energy_recommendations",
    "usage_analysis": "usage_analysis",
    "future_estimate": "future_estimate",
    "general_electricity": "general_electricity",
    "general_question": "general_question",
}


def _after_input(state: AgentState) -> str:
    return "respond" if state.get("error") else "understand"


def _route_intent(state: AgentState) -> str:
    return _ROUTE_TO_NODE.get(
        state.get("route", "general_question"),
        "general_question",
    )


def build_workflow():
    """Compile the assistant nodes into a request-scoped conditional graph."""
    graph = StateGraph(AgentState)
    graph.add_node("input", input_node)
    graph.add_node("query_understanding", classify_intent_node)
    graph.add_node("intent_router", intent_router_node)
    graph.add_node("bill_analysis", bill_analysis_node)
    graph.add_node("calculation", calculation_node)
    graph.add_node("energy_recommendations", energy_recommendations_node)
    graph.add_node("usage_analysis", usage_analysis_node)
    graph.add_node("future_estimate", future_estimate_node)
    graph.add_node("general_electricity", general_electricity_node)
    graph.add_node("general_question", general_question_node)
    graph.add_node("response_generation", response_node)

    graph.add_edge(START, "input")
    graph.add_conditional_edges(
        "input",
        _after_input,
        {
            "understand": "query_understanding",
            "respond": "response_generation",
        },
    )
    graph.add_edge("query_understanding", "intent_router")
    graph.add_conditional_edges(
        "intent_router",
        _route_intent,
        _ROUTE_TO_NODE,
    )
    for node in _ROUTE_TO_NODE.values():
        graph.add_edge(node, "response_generation")
    graph.add_edge("response_generation", END)
    return graph.compile()


_WORKFLOW = build_workflow()


def invoke_wattwise_graph(state: AgentState) -> AgentState:
    """Validate, route, call existing services, and generate one response."""
    return _WORKFLOW.invoke(state)
