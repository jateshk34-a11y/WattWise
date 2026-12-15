"""Deterministic routing and response nodes for the WattWise workflow."""

from __future__ import annotations

import re
from decimal import Decimal
from numbers import Real
from typing import Mapping

from backend.agent.prompts import WORKFLOW_GUIDANCE
from backend.agent.state import AgentState, Intent
from backend.services import explainer
from backend.services.calculator import NumericInput, calculate_bill


_CALCULATION_TERMS = re.compile(
    r"\b(calculate|calculation|recalculate|compute|estimate)\b",
    re.IGNORECASE,
)
_BILL_REFERENCE = re.compile(
    r"\b(?:my|this|uploaded|confirmed)\s+(?:(?:uploaded|confirmed)\s+)?"
    r"(?:electricity\s+)?bill\b|\b(?:electricity\s+)?bill\b",
    re.IGNORECASE,
)
_BILL_EXPLANATION_TERMS = re.compile(
    r"\b(why|explain|break\s+down|high|higher|increase|increased)\b",
    re.IGNORECASE,
)
_OCR_REFERENCE = re.compile(
    r"\b(uploaded|extracted|ocr|on my bill|from my bill|my bill shows|my bill says)\b",
    re.IGNORECASE,
)
_BILL_FIELD_TERMS = re.compile(
    r"\b(due date|billing month|units|meter reading|provider|"
    r"electricity charges|fixed charges|taxes|adjustments|total payable)\b",
    re.IGNORECASE,
)
_ELECTRICITY_TERMS = re.compile(
    r"\b(electricity|electric|bill|fpa|fuel price adjustment|kwh|units|"
    r"tariff|fixed charges|tax|meter|consumption|charges)\b",
    re.IGNORECASE,
)
_HISTORY_LIMIT = 20
_CALCULATOR_FIELDS = (
    "units_consumed",
    "per_unit_rate",
    "fixed_charges",
    "taxes",
    "adjustments",
)


def input_node(state: AgentState) -> dict[str, object]:
    """Validate the question and remove unsafe/unnecessary context at graph entry."""
    raw_question = state.get("question")
    if not isinstance(raw_question, str) or not raw_question.strip():
        message = "Enter a question for WattWise."
        return {"question": "", "error": message, "answer": message, "tool_result": None}
    question = raw_question.strip()
    if len(question) > explainer.MAX_USER_MESSAGE_LENGTH:
        message = (
            f"Keep each question under "
            f"{explainer.MAX_USER_MESSAGE_LENGTH:,} characters."
        )
        return {
            "question": question,
            "error": message,
            "answer": message,
            "tool_result": None,
        }

    history: list[dict[str, object]] = []
    raw_history = state.get("conversation_history", [])
    if isinstance(raw_history, (list, tuple)):
        for item in raw_history:
            if not isinstance(item, Mapping):
                continue
            role = item.get("role")
            content = item.get("content")
            if role not in {"user", "assistant"} or not isinstance(content, str):
                continue
            history.append(
                {
                    "role": role,
                    "content": content,
                    "is_error": bool(item.get("is_error", False)),
                }
            )

    update: dict[str, object] = {
        "question": question,
        "conversation_history": history[-_HISTORY_LIMIT:],
        "confirmed_bill": explainer.sanitize_confirmed_bill(
            state.get("confirmed_bill")
        ),
        "historical_context_consent": (
            state.get("historical_context_consent") is True
        ),
        "historical_context": (
            explainer.sanitize_historical_context(state.get("historical_context"))
            if state.get("historical_context_consent") is True
            else None
        ),
        "tool_result": None,
        "answer": "",
        "error": None,
    }

    calculator_inputs = state.get("calculator_inputs")
    if calculator_inputs is not None:
        update["calculator_inputs"] = calculator_inputs
    calculator_result = state.get("calculator_result")
    if calculator_result is not None:
        update["calculator_result"] = calculator_result
    return update


def classify_intent_node(state: AgentState) -> dict[str, Intent]:
    """Classify locally so routing does not require an extra Groq request."""
    if state.get("error"):
        return {"intent": "general_question"}

    question = state.get("question", "")
    if _CALCULATION_TERMS.search(question):
        intent: Intent = "calculation"
    elif (
        _OCR_REFERENCE.search(question)
        and _BILL_FIELD_TERMS.search(question)
    ):
        intent = "ocr_bill_question"
    elif (
        _BILL_REFERENCE.search(question)
        and _BILL_EXPLANATION_TERMS.search(question)
    ):
        intent = "bill_explanation"
    elif _BILL_REFERENCE.search(question) and _BILL_FIELD_TERMS.search(question):
        intent = "ocr_bill_question"
    elif _ELECTRICITY_TERMS.search(question):
        intent = "general_electricity"
    else:
        intent = "general_question"
    return {"intent": intent}


def bill_explanation_node(state: AgentState) -> dict[str, object]:
    """Prepare a bill explanation using only sanitized, user-confirmed fields."""
    bill = state.get("confirmed_bill") or {}
    return {
        "tool_result": {
            "intent": "bill_explanation",
            "confirmed_fields": sorted(bill),
        }
    }


def _numeric_input(value: object, field_name: str) -> NumericInput | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise TypeError(f"{field_name} must be an integer or a real number.")
    return value


def calculation_node(state: AgentState) -> dict[str, object]:
    """Calculate with the existing Python engine; never delegate arithmetic to Groq."""
    raw_inputs = state.get("calculator_inputs")
    current_result = state.get("calculator_result")
    if raw_inputs is None:
        if isinstance(current_result, Mapping):
            return {
                "tool_result": {
                    "intent": "calculation",
                    "source": "current_python_calculation",
                }
            }
        message = (
            "To calculate an estimate, enter units, per-unit rate, fixed charges, "
            "taxes, and adjustments in the calculator, then submit it. Enter 0 "
            "for any amount that does not apply."
        )
        return {
            "calculator_result": None,
            "error": message,
            "answer": message,
            "tool_result": {"intent": "calculation", "status": "needs_inputs"},
        }

    if not isinstance(raw_inputs, Mapping):
        message = "Calculator inputs must be supplied as named numeric values."
        return {
            "calculator_result": None,
            "error": message,
            "answer": message,
            "tool_result": {"intent": "calculation", "status": "invalid_inputs"},
        }

    missing = [field for field in _CALCULATOR_FIELDS if field not in raw_inputs]
    if missing:
        message = (
            "Calculator inputs are incomplete. Provide: "
            + ", ".join(missing)
            + ". Enter 0 for any amount that does not apply."
        )
        return {
            "calculator_result": None,
            "error": message,
            "answer": message,
            "tool_result": {"intent": "calculation", "status": "needs_inputs"},
        }

    try:
        result = calculate_bill(
            units_consumed=_numeric_input(
                raw_inputs.get("units_consumed"), "Units consumed (kWh)"
            ),
            per_unit_rate=_numeric_input(
                raw_inputs.get("per_unit_rate"), "Per-unit rate"
            ),
            fixed_charges=_numeric_input(
                raw_inputs.get("fixed_charges"), "Fixed charges"
            ),
            taxes=_numeric_input(raw_inputs.get("taxes"), "Taxes"),
            adjustments=_numeric_input(
                raw_inputs.get("adjustments"), "Additional adjustments"
            ),
        )
    except (TypeError, ValueError) as error:
        message = str(error)
        return {
            "calculator_result": None,
            "error": message,
            "answer": message,
            "tool_result": {"intent": "calculation", "status": "invalid_inputs"},
        }

    return {
        "calculator_result": result,
        "error": None,
        "tool_result": {
            "intent": "calculation",
            "source": "python_calculator",
        },
    }


def confirmed_bill_context_node(state: AgentState) -> dict[str, object]:
    """Describe available confirmed fields without exposing OCR lines or identifiers."""
    bill = state.get("confirmed_bill") or {}
    return {
        "tool_result": {
            "intent": "ocr_bill_question",
            "confirmed_fields": sorted(
                field
                for field, item in bill.items()
                if item.get("verification_status") == "user_confirmed"
            ),
            "unavailable_fields": sorted(
                field
                for field, item in bill.items()
                if item.get("verification_status")
                in {"user_confirmed_missing", "user_confirmed_unavailable"}
            ),
        }
    }


def general_electricity_node(_state: AgentState) -> dict[str, object]:
    """Mark the response as general electricity information, not bill evidence."""
    return {
        "tool_result": {
            "intent": _state.get("intent", "general_electricity"),
        }
    }


def general_question_node(_state: AgentState) -> dict[str, object]:
    """Route ambiguous or out-of-domain requests to a cautious general response."""
    return {
        "tool_result": {
            "intent": _state.get("intent", "general_question"),
        }
    }


def response_node(state: AgentState) -> dict[str, object]:
    """Generate the final answer with one Groq call, unless validation already failed."""
    error = state.get("error")
    if error:
        return {"answer": error}

    intent = state.get("intent", "general_question")
    try:
        answer = explainer.generate_assistant_response(
            question=state.get("question", ""),
            conversation_history=state.get("conversation_history", []),
            confirmed_bill=state.get("confirmed_bill"),
            calculation_result=state.get("calculator_result"),
            historical_context=state.get("historical_context"),
            workflow_guidance=WORKFLOW_GUIDANCE.get(
                intent,
                WORKFLOW_GUIDANCE["general_question"],
            ),
        )
    except explainer.AssistantError as error:
        message = str(error)
        return {"answer": message, "error": message}
    return {"answer": answer, "error": None}
