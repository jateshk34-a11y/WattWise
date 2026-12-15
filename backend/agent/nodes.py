"""Deterministic routing and response nodes for the WattWise workflow."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from numbers import Real
from pathlib import Path

from backend.agent.prompts import WORKFLOW_GUIDANCE
from backend.agent.state import AgentState, Intent
from backend.agent.tools import load_confirmed_history, load_latest_confirmed_bill
from backend.services.assistant_context import build_historical_assistant_context
from backend.services.bill_comparison import compare_bills
from backend.services.bill_history import BillHistoryError
from backend.services.data_analyzer import analyze_consumption
from backend.services import explainer
from backend.services.calculator import NumericInput, calculate_bill
from backend.services.future_bill import estimate_future_bill
from backend.services.predictor import predict_next_month_consumption
from backend.services.recommendations import generate_recommendations


log = logging.getLogger(__name__)
_FUTURE_ESTIMATE_TERMS = re.compile(
    r"\b(future|forecast|predict(?:ion|ed)?|next\s+(?:month|bill)|upcoming|"
    r"aglay?|agli|mustaqbil)\b|پیش گوئی|اگلے ماہ|آئندہ بل",
    re.IGNORECASE,
)
_RECOMMENDATION_TERMS = re.compile(
    r"\b(recommend(?:ation|ations)?|suggest(?:ion|ions)?|tips?|save energy|"
    r"energy[- ]saving|reduce|lower|bachat|kam karein)\b|تجویز|سفارش|بچت|کم کریں",
    re.IGNORECASE,
)
_USAGE_ANALYSIS_TERMS = re.compile(
    r"\b(usage analysis|consumption analysis|my usage|my consumption|usage data|"
    r"usage trend|consumption trend|usage history|consumption history|"
    r"analy[sz]e (?:my )?(?:usage|consumption)|usage increase|consumption "
    r"increase|usage decrease|consumption decrease|month.to.month|history|"
    r"historical|increased|increase|decreased|decrease|khapat|istamal)\b|"
    r"استعمال میں اضافہ|استعمال میں کمی|کھپت میں اضافہ|کھپت میں کمی",
    re.IGNORECASE,
)
_CALCULATION_TERMS = re.compile(
    r"\b(calculate|calculation|recalculate|compute|estimate|hisab|hisaab)\b|حساب",
    re.IGNORECASE,
)
_BILL_REFERENCE = re.compile(
    r"\b(?:my|this|uploaded|confirmed)\s+(?:(?:uploaded|confirmed)\s+)?"
    r"(?:electricity\s+)?bill\b|\b(?:electricity\s+)?bill\b|بل",
    re.IGNORECASE,
)
_BILL_EXPLANATION_TERMS = re.compile(
    r"\b(why|explain|break\s+down|high|higher|increase|increased)\b|"
    r"کیوں|سمجھائیں|وضاحت|زیادہ|اضافہ",
    re.IGNORECASE,
)
_BILL_FIELD_TERMS = re.compile(
    r"\b(due date|billing month|units|meter reading|provider|"
    r"electricity charges|fixed charges|taxes|adjustments|total payable)\b|"
    r"تاریخ|مہینہ|یونٹس|میٹر|چارجز|ٹیکس|قابل ادائیگی",
    re.IGNORECASE,
)
_ELECTRICITY_TERMS = re.compile(
    r"\b(electricity|electric|bill|fpa|fuel price adjustment|kwh|units|"
    r"tariff|fixed charges|tax|meter|consumption|charges)\b|بجلی|بل|یونٹ|چارجز",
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
_NUMBER_PATTERN = r"-?\d[\d,]*(?:\.\d+)?"
_CALCULATOR_VALUE_PATTERNS = {
    "units_consumed": (
        rf"(?:units?\s*(?:consumed|used)?|consumption|usage|khapat)\s*(?:is|are|of|:|=)?\s*(?P<value>{_NUMBER_PATTERN})",
        rf"(?P<value>{_NUMBER_PATTERN})\s*(?:kwh|units?)",
    ),
    "per_unit_rate": (
        rf"(?:per[-\s]?unit\s+rate|rate\s+per\s+(?:unit|kwh)|unit\s+rate|tariff|rate)\s*(?:is|of|:|=)?\s*(?:rs\.?|pkr|₨)?\s*(?P<value>{_NUMBER_PATTERN})",
        rf"(?:rs\.?|pkr|₨)?\s*(?P<value>{_NUMBER_PATTERN})\s*(?:per|/)\s*(?:kwh|unit)",
    ),
    "fixed_charges": (
        rf"fixed\s+charges?\s*(?:are|is|of|:|=)?\s*(?:rs\.?|pkr|₨)?\s*(?P<value>{_NUMBER_PATTERN})",
    ),
    "taxes": (
        rf"(?:sales\s+tax|tax(?:es)?|gst)\s*(?:are|is|of|:|=)?\s*(?:rs\.?|pkr|₨)?\s*(?P<value>{_NUMBER_PATTERN})",
    ),
    "adjustments": (
        rf"(?:additional\s+)?adjustments?\s*(?:are|is|of|:|=)?\s*(?:rs\.?|pkr|₨)?\s*(?P<value>{_NUMBER_PATTERN})",
    ),
}
_CONFIRMED_CALCULATOR_FIELDS = {
    "units_consumed": "units_consumed_kwh",
    "per_unit_rate": "per_unit_rate",
    "fixed_charges": "fixed_charges",
    "taxes": "taxes",
    "adjustments": "adjustments",
}
_CALCULATOR_LABELS = {
    "units_consumed": {
        "English": "units consumed (kWh)",
        "Urdu": "استعمال شدہ یونٹس (kWh)",
        "Roman Urdu": "istamal shuda units (kWh)",
    },
    "per_unit_rate": {
        "English": "the per-unit rate",
        "Urdu": "فی یونٹ نرخ",
        "Roman Urdu": "per-unit rate",
    },
    "fixed_charges": {
        "English": "fixed charges",
        "Urdu": "مقررہ چارجز",
        "Roman Urdu": "fixed charges",
    },
    "taxes": {
        "English": "taxes",
        "Urdu": "ٹیکس",
        "Roman Urdu": "taxes",
    },
    "adjustments": {
        "English": "adjustments",
        "Urdu": "ایڈجسٹمنٹ",
        "Roman Urdu": "adjustments",
    },
}


def _extract_calculator_inputs(question: str) -> dict[str, float]:
    extracted: dict[str, float] = {}
    for field, patterns in _CALCULATOR_VALUE_PATTERNS.items():
        for pattern in patterns:
            match = re.search(pattern, question, re.IGNORECASE)
            if match:
                extracted[field] = float(match.group("value").replace(",", ""))
                break
    return extracted


def _localized_message(
    question: str,
    history: Sequence[Mapping[str, object]],
    english: str,
    roman_urdu: str,
    urdu: str,
) -> str:
    language = explainer.detect_response_language(question, history)
    if language == "Urdu":
        return urdu
    if language == "Roman Urdu":
        return roman_urdu
    return english


def _database_path(state: AgentState) -> Path | str | None:
    value = state.get("database_path")
    return value if isinstance(value, (Path, str)) else None


def _history_context(
    history: Sequence[Mapping[str, object]],
    *,
    comparison: Mapping[str, object] | None = None,
    prediction: Mapping[str, object] | None = None,
    future_estimate: Mapping[str, object] | None = None,
) -> dict[str, object]:
    analysis = analyze_consumption(history)
    recommendations = generate_recommendations(history)
    return build_historical_assistant_context(
        analysis,
        recommendations,
        comparison=comparison,
        prediction=prediction,
        future_estimate=future_estimate,
    )


def _history_access_error(state: AgentState) -> dict[str, object]:
    message = _localized_message(
        state.get("question", ""),
        state.get("conversation_history", []),
        "Saved bill history is temporarily unavailable. Please try again.",
        "Saved bill history filhal available nahin. Meherbani karke dobara koshish karein.",
        "محفوظ بل کی تاریخ فی الحال دستیاب نہیں۔ براہِ کرم دوبارہ کوشش کریں۔",
    )
    return {
        "error": message,
        "answer": message,
        "tool_result": {"status": "tool_error"},
    }


def _confirmed_calculator_inputs(
    confirmed_bill: Mapping[str, object] | None,
) -> dict[str, object]:
    if not isinstance(confirmed_bill, Mapping):
        return {}
    inputs: dict[str, object] = {}
    for calculator_field, bill_field in _CONFIRMED_CALCULATOR_FIELDS.items():
        field = confirmed_bill.get(bill_field)
        if not isinstance(field, Mapping):
            continue
        value = field.get("value")
        if field.get("verification_status") == "user_confirmed" and isinstance(
            value, (Real, Decimal)
        ) and not isinstance(value, bool):
            inputs[calculator_field] = value
    return inputs


def _missing_calculator_inputs_message(
    question: str,
    history: list[dict[str, object]],
    missing: list[str],
) -> str:
    language = explainer.detect_response_language(question, history)
    labels = ", ".join(_CALCULATOR_LABELS[field][language] for field in missing)
    if language == "Urdu":
        return (
            f"درست بل حساب کرنے کے لیے براہِ کرم یہ معلومات دیں: {labels}۔ "
            "جو چارج لاگو نہ ہو، اس کے لیے 0 بتائیں۔ صرف کل رقم سے بل کی "
            "تفصیل اخذ نہیں کی جا سکتی۔"
        )
    if language == "Roman Urdu":
        return (
            f"Bill ka sahi hisaab karne ke liye yeh values bhejein: {labels}. "
            "Jo charge apply na ho uske liye 0 dein. Sirf total amount se "
            "bill ki tafseel calculate nahi ho sakti."
        )
    return (
        f"To calculate the bill breakdown, please provide: {labels}. Enter 0 "
        "for any charge that does not apply. A total amount alone is not "
        "enough to derive the bill details."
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
            if state.get("confirmed_bill_consent") is True
            else None
        ),
        "connection_id": state.get("connection_id"),
        "database_path": state.get("database_path"),
        "confirmed_bill_consent": (
            state.get("confirmed_bill_consent") is True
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
    else:
        extracted_inputs = _confirmed_calculator_inputs(update["confirmed_bill"])
        extracted_inputs.update(_extract_calculator_inputs(question))
        if extracted_inputs:
            update["calculator_inputs"] = extracted_inputs
    calculator_result = state.get("calculator_result")
    if calculator_result is not None:
        update["calculator_result"] = calculator_result
    return update


def classify_intent_node(state: AgentState) -> dict[str, Intent]:
    """Understand the query locally; no extra Groq request is needed to route."""
    if state.get("error"):
        return {"intent": "general_question"}

    question = state.get("question", "")
    intent: Intent
    if _FUTURE_ESTIMATE_TERMS.search(question):
        intent = "future_estimate"
    elif _RECOMMENDATION_TERMS.search(question):
        intent = "energy_recommendations"
    elif _CALCULATION_TERMS.search(question):
        intent = "calculation"
    elif (
        _BILL_REFERENCE.search(question)
        and re.search(r"\b(increase|increased|higher|went up|rise|risen)\b", question, re.IGNORECASE)
    ) or _USAGE_ANALYSIS_TERMS.search(question):
        intent = "usage_analysis"
    elif _BILL_REFERENCE.search(question) and (
        _BILL_EXPLANATION_TERMS.search(question)
        or _BILL_FIELD_TERMS.search(question)
        or re.search(r"\b(amount|details|breakdown|latest)\b", question, re.IGNORECASE)
    ):
        intent = "bill_analysis"
    elif _ELECTRICITY_TERMS.search(question):
        intent = "general_electricity"
    else:
        intent = "general_question"
    return {"intent": intent}


def intent_router_node(state: AgentState) -> dict[str, Intent]:
    """Expose the understood intent as the LangGraph conditional route."""
    return {"route": state.get("intent", "general_question")}


def _bill_consent_message(state: AgentState) -> str:
    return _localized_message(
        state.get("question", ""),
        state.get("conversation_history", []),
        "To access bill details, enable “Include latest saved bill details” and send your question again.",
        "Bill ki tafseel ke liye “Include latest saved bill details” ko select karke sawal dobara bhejein.",
        "بل کی تفصیل کے لیے “Include latest saved bill details” منتخب کریں اور سوال دوبارہ بھیجیں۔",
    )


def _history_consent_message(state: AgentState) -> str:
    return _localized_message(
        state.get("question", ""),
        state.get("conversation_history", []),
        "To analyze saved history, enable “Include a sanitized summary of saved history” and send your question again.",
        "Saved history ke tajziye ke liye “Include a sanitized summary of saved history” select karke sawal dobara bhejein.",
        "محفوظ تاریخ کے تجزیے کے لیے “Include a sanitized summary of saved history” منتخب کریں اور سوال دوبارہ بھیجیں۔",
    )


def _no_bill_message(state: AgentState) -> str:
    return _localized_message(
        state.get("question", ""),
        state.get("conversation_history", []),
        "No confirmed saved bill is available for this connection yet.",
        "Is connection ke liye abhi koi confirmed bill save nahin hai.",
        "اس کنکشن کے لیے ابھی کوئی تصدیق شدہ بل محفوظ نہیں ہے۔",
    )


def _no_history_message(state: AgentState) -> str:
    return _localized_message(
        state.get("question", ""),
        state.get("conversation_history", []),
        "No confirmed saved bill history is available for this connection yet.",
        "Is connection ki confirmed bill history abhi available nahin hai.",
        "اس کنکشن کی تصدیق شدہ بل ہسٹری ابھی دستیاب نہیں ہے۔",
    )


def _consented_history(
    state: AgentState,
) -> tuple[list[dict[str, object]] | None, dict[str, object] | None]:
    if state.get("historical_context_consent") is not True:
        message = _history_consent_message(state)
        return None, {
            "answer": message,
            "missing_information": ["historical_context_consent"],
            "tool_result": {"status": "needs_consent"},
        }
    database_path = _database_path(state)
    if database_path is None:
        return None, _history_access_error(state)
    try:
        history = load_confirmed_history(
            state.get("connection_id"),
            database_path,
        )
    except (BillHistoryError, OSError, TypeError, ValueError):
        log.exception("Assistant history load failed")
        return None, _history_access_error(state)
    return history, None


def bill_analysis_node(state: AgentState) -> dict[str, object]:
    """Load and explain only the latest confirmed bill after explicit consent."""
    if state.get("confirmed_bill_consent") is not True:
        message = _bill_consent_message(state)
        return {
            "answer": message,
            "missing_information": ["confirmed_bill_consent"],
            "tool_result": {"intent": "bill_analysis", "status": "needs_consent"},
        }

    bill = state.get("confirmed_bill")
    if not bill:
        database_path = _database_path(state)
        if database_path is None:
            return _history_access_error(state)
        try:
            bill = load_latest_confirmed_bill(
                state.get("connection_id"),
                database_path,
            )
        except (BillHistoryError, OSError, TypeError, ValueError):
            log.exception("Assistant confirmed-bill load failed")
            return _history_access_error(state)
    safe_bill = explainer.sanitize_confirmed_bill(bill)
    if not safe_bill:
        message = _no_bill_message(state)
        return {
            "confirmed_bill": None,
            "answer": message,
            "tool_result": {"intent": "bill_analysis", "status": "no_data"},
        }
    return {
        "confirmed_bill": safe_bill,
        "tool_result": {
            "intent": "bill_analysis",
            "confirmed_fields": sorted(safe_bill),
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
    bill = state.get("confirmed_bill")
    if state.get("confirmed_bill_consent") is True and not bill:
        database_path = _database_path(state)
        if database_path is not None:
            try:
                bill = load_latest_confirmed_bill(
                    state.get("connection_id"),
                    database_path,
                )
            except (BillHistoryError, OSError, TypeError, ValueError):
                return _history_access_error(state)
    if bill:
        bill = explainer.sanitize_confirmed_bill(bill)
    supplied_inputs = state.get("calculator_inputs")
    raw_inputs: dict[str, object] = _confirmed_calculator_inputs(bill)
    raw_inputs.update(_extract_calculator_inputs(state.get("question", "")))
    if isinstance(supplied_inputs, Mapping):
        raw_inputs.update(supplied_inputs)
    current_result = state.get("calculator_result")
    if not raw_inputs:
        if isinstance(current_result, Mapping):
            return {
                "tool_result": {
                    "intent": "calculation",
                    "source": "current_python_calculation",
                }
            }
        message = _missing_calculator_inputs_message(
            state.get("question", ""),
            state.get("conversation_history", []),
            list(_CALCULATOR_FIELDS),
        )
        return {
            "calculator_result": None,
            "error": message,
            "answer": message,
            "missing_information": list(_CALCULATOR_FIELDS),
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

    missing = [field for field in _CALCULATOR_FIELDS if raw_inputs.get(field) is None]
    if missing:
        message = _missing_calculator_inputs_message(
            state.get("question", ""),
            state.get("conversation_history", []),
            missing,
        )
        return {
            "calculator_result": None,
            "error": message,
            "answer": message,
            "missing_information": missing,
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
        "confirmed_bill": bill,
        "tool_result": {
            "intent": "calculation",
            "source": "python_calculator",
        },
    }


def energy_recommendations_node(state: AgentState) -> dict[str, object]:
    """Reuse the existing history-based recommendation service."""
    history, early_result = _consented_history(state)
    if early_result is not None:
        return {**early_result, "tool_result": {
            **early_result.get("tool_result", {}),
            "intent": "energy_recommendations",
        }}
    if history is None:
        return _history_access_error(state)
    try:
        recommendations = generate_recommendations(history)
        context = _history_context(history)
    except (TypeError, ValueError):
        log.exception("Assistant recommendation workflow failed")
        return _history_access_error(state)
    return {
        "confirmed_history": history,
        "historical_context": context,
        "tool_result": {
            "intent": "energy_recommendations",
            "status": "ready",
            "history_status": recommendations["history_status"],
            "recommendation_count": (
                len(recommendations["personalized_observations"])
                + len(recommendations["general_suggestions"])
            ),
        }
    }


def usage_analysis_node(state: AgentState) -> dict[str, object]:
    """Analyze confirmed usage and the latest bill comparison, without inferring causes."""
    history, early_result = _consented_history(state)
    if early_result is not None:
        return {**early_result, "tool_result": {
            **early_result.get("tool_result", {}),
            "intent": "usage_analysis",
        }}
    if history is None:
        return _history_access_error(state)
    if not history:
        message = _no_history_message(state)
        return {
            "confirmed_history": [],
            "answer": message,
            "tool_result": {"intent": "usage_analysis", "status": "no_data"},
        }
    try:
        analysis = analyze_consumption(history)
        comparison = (
            compare_bills(history[-2], history[-1])
            if len(history) > 1
            else None
        )
        context = _history_context(history, comparison=comparison)
    except (TypeError, ValueError):
        log.exception("Assistant usage analysis failed")
        return _history_access_error(state)
    return {
        "confirmed_history": history,
        "historical_context": context,
        "tool_result": {
            "intent": "usage_analysis",
            "status": "ready",
            "observed_months": analysis["months_with_consumption"],
            "comparison_available": comparison is not None,
        },
    }


def future_estimate_node(state: AgentState) -> dict[str, object]:
    """Reuse the consumption predictor and existing user-input bill estimator."""
    history, early_result = _consented_history(state)
    if early_result is not None:
        return {**early_result, "tool_result": {
            **early_result.get("tool_result", {}),
            "intent": "future_estimate",
        }}
    if history is None:
        return _history_access_error(state)
    try:
        prediction = predict_next_month_consumption(history)
    except (TypeError, ValueError):
        log.exception("Assistant future prediction failed")
        return _history_access_error(state)

    if prediction["status"] != "predicted":
        message = _localized_message(
            state.get("question", ""),
            state.get("conversation_history", []),
            "A future estimate needs at least three consecutive confirmed monthly bills. "
            "No missing months are filled in.",
            "Future estimate ke liye kam az kam teen musalsal confirmed mahino ke bills chahiye. "
            "Missing months ko fill nahin kiya jata.",
            "مستقبل کے تخمینے کے لیے کم از کم تین مسلسل تصدیق شدہ ماہانہ بل درکار ہیں۔ "
            "غائب مہینوں کی معلومات فرض نہیں کی جاتیں۔",
        )
        return {
            "confirmed_history": history,
            "answer": message,
            "tool_result": {
                "intent": "future_estimate",
                "status": prediction["status"],
                "prediction": prediction,
            },
        }

    inputs = _extract_calculator_inputs(state.get("question", ""))
    rate = inputs.get("per_unit_rate")
    if rate is None:
        usage = f"{prediction['predicted_consumption_kwh']:,.2f}"
        period = str(prediction["predicted_period"])
        message = _localized_message(
            state.get("question", ""),
            state.get("conversation_history", []),
            f"Based on the latest three consecutive confirmed periods, approximate consumption "
            f"for {period} is {usage} kWh. This is not a guaranteed bill. To estimate the "
            "amount, provide the per-unit rate. Fixed charges, taxes, and adjustments are optional.",
            f"Latest teen musalsal confirmed mahino ke mutabiq {period} ke liye taqreebi istemal "
            f"{usage} kWh hai. Yeh guaranteed bill nahin. Raqum estimate karne ke liye per-unit "
            "rate dein. Fixed charges, taxes aur adjustments optional hain.",
            f"تازہ ترین تین مسلسل تصدیق شدہ مہینوں کے مطابق {period} کا تخمینی استعمال "
            f"{usage} kWh ہے۔ یہ یقینی بل نہیں ہے۔ رقم کا تخمینہ لگانے کے لیے فی یونٹ نرخ دیں۔ "
            "فکسڈ چارجز، ٹیکس اور ایڈجسٹمنٹ اختیاری ہیں۔",
        )
        try:
            context = _history_context(history, prediction=prediction)
        except (TypeError, ValueError):
            log.exception("Assistant future prediction context failed")
            return _history_access_error(state)
        return {
            "confirmed_history": history,
            "historical_context": context,
            "missing_information": ["per_unit_rate"],
            "answer": message,
            "tool_result": {
                "intent": "future_estimate",
                "status": "needs_rate",
                "prediction": prediction,
            },
        }

    optional_fields = ("fixed_charges", "taxes", "adjustments")
    try:
        estimate = estimate_future_bill(
            prediction,
            per_unit_rate=rate,
            fixed_charges=inputs.get("fixed_charges"),
            taxes=inputs.get("taxes"),
            adjustments=inputs.get("adjustments"),
        )
        future_estimate = {
            **estimate,
            "optional_amounts_supplied": {
                field: field in inputs
                for field in optional_fields
            },
        }
        context = _history_context(
            history,
            prediction=prediction,
            future_estimate=future_estimate,
        )
    except (TypeError, ValueError):
        log.exception("Assistant future bill estimate failed")
        return _history_access_error(state)
    return {
        "confirmed_history": history,
        "historical_context": context,
        "calculator_result": estimate,
        "tool_result": {
            "intent": "future_estimate",
            "status": "estimated",
            "source": "future_bill_service",
        },
    }


def general_electricity_node(_state: AgentState) -> dict[str, object]:
    """Route general electricity questions to the existing Groq response node."""
    return {
        "tool_result": {
            "intent": "general_electricity",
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
    existing_answer = state.get("answer")
    if existing_answer:
        return {"answer": existing_answer}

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
