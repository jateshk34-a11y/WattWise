import unittest
from unittest.mock import Mock, patch

from langchain_core.messages import AIMessage

from backend.agent.graph import invoke_wattwise_graph
from backend.agent.nodes import classify_intent_node, input_node
from backend.services import explainer


_CALCULATOR_INPUTS = {
    "units_consumed": 10,
    "per_unit_rate": 2,
    "fixed_charges": 5,
    "taxes": 1,
    "adjustments": -1,
}
_CONFIRMED_BILL = {
    "units_consumed_kwh": {
        "value": 10,
        "verification_status": "user_confirmed",
    },
    "total_payable": {
        "value": 25,
        "verification_status": "user_confirmed",
    },
}
_HISTORY = [
    {
        "billing_period": period,
        "units_consumed_kwh": usage,
        "electricity_charges": usage * 2,
        "fixed_charges": 3,
        "taxes": 1,
        "adjustments": 0,
        "total_payable": usage * 2 + 4,
        "provider": "QA Utility",
    }
    for period, usage in (("2026-01", 100), ("2026-02", 120), ("2026-03", 140))
]


def _mock_client(answer: str = "Mock answer.") -> Mock:
    client = Mock()
    client.invoke.return_value = AIMessage(content=answer)
    return client


class IntentRoutingTests(unittest.TestCase):
    def test_classifier_assigns_all_workflow_intents(self) -> None:
        cases = (
            ("Why is my bill so high?", "bill_analysis", {}),
            (
                "Calculate my bill",
                "calculation",
                {"calculator_inputs": _CALCULATOR_INPUTS},
            ),
            (
                "What due date did my uploaded bill show?",
                "bill_analysis",
                {},
            ),
            ("Why did my electricity bill increase?", "usage_analysis", {}),
            ("Analyze my usage.", "usage_analysis", {}),
            ("Give me energy-saving recommendations.", "energy_recommendations", {}),
            ("Estimate my future bill next month.", "future_estimate", {}),
            ("What does FPA mean?", "general_electricity", {}),
            ("Explain photosynthesis.", "general_question", {}),
        )
        for question, expected_intent, additional_state in cases:
            with self.subTest(intent=expected_intent):
                state = input_node({"question": question, **additional_state})
                self.assertEqual(
                    classify_intent_node(state)["intent"],
                    expected_intent,
                )

    def test_ambiguous_question_falls_back_to_general_question(self) -> None:
        state = input_node({"question": "Tell me about it."})

        self.assertEqual(
            classify_intent_node(state)["intent"],
            "general_question",
        )

    def test_langgraph_routes_each_intent_with_one_response_call(self) -> None:
        cases = (
            (
                "Why is my bill so high?",
                "bill_analysis",
                {
                    "confirmed_bill_consent": True,
                    "confirmed_bill": _CONFIRMED_BILL,
                },
            ),
            (
                "Calculate my bill.",
                "calculation",
                {"calculator_inputs": _CALCULATOR_INPUTS},
            ),
            (
                "What due date did my uploaded bill show?",
                "bill_analysis",
                {
                    "confirmed_bill_consent": True,
                    "confirmed_bill": {
                        "due_date": {
                            "value": "2026-12-20",
                            "verification_status": "user_confirmed",
                        }
                    },
                },
            ),
            (
                "Why did my electricity bill increase?",
                "usage_analysis",
                {
                    "historical_context_consent": True,
                    "database_path": "unused-test.db",
                },
            ),
            (
                "Give me energy-saving recommendations.",
                "energy_recommendations",
                {
                    "historical_context_consent": True,
                    "database_path": "unused-test.db",
                },
            ),
            (
                "Estimate my future bill next month at rate per kWh Rs 2.",
                "future_estimate",
                {
                    "historical_context_consent": True,
                    "database_path": "unused-test.db",
                },
            ),
            ("What does FPA mean?", "general_electricity", {}),
            ("Explain photosynthesis.", "general_question", {}),
        )
        for question, expected_intent, additional_state in cases:
            with self.subTest(intent=expected_intent):
                with (
                    patch(
                        "backend.agent.nodes.load_latest_confirmed_bill",
                        return_value=_CONFIRMED_BILL,
                    ),
                    patch(
                        "backend.agent.nodes.load_confirmed_history",
                        return_value=_HISTORY,
                    ),
                    patch(
                        "backend.agent.nodes.explainer.generate_assistant_response",
                        return_value="Mock answer.",
                    ) as generate_response,
                ):
                    result = invoke_wattwise_graph(
                        {"question": question, **additional_state}
                    )

                self.assertEqual(result["intent"], expected_intent)
                self.assertEqual(result["route"], expected_intent)
                self.assertEqual(result["tool_result"]["intent"], expected_intent)
                self.assertEqual(result["answer"], "Mock answer.")
                generate_response.assert_called_once()
                if expected_intent == "future_estimate":
                    self.assertEqual(
                        result["calculator_result"]["units_consumed_kwh"],
                        120,
                    )
                    self.assertEqual(
                        result["calculator_result"]["total_payable"],
                        240,
                    )


class ConsentAndHistoryTests(unittest.TestCase):
    def test_bill_analysis_requires_consent_before_loading_saved_data(self) -> None:
        with (
            patch("backend.agent.nodes.load_latest_confirmed_bill") as load_bill,
            patch("backend.agent.nodes.explainer.generate_assistant_response") as groq,
        ):
            result = invoke_wattwise_graph(
                {
                    "question": "Explain my saved bill.",
                    "connection_id": 11,
                    "database_path": "unused-test.db",
                }
            )

        self.assertEqual(result["intent"], "bill_analysis")
        self.assertEqual(result["tool_result"]["status"], "needs_consent")
        self.assertIn("Include latest saved bill details", result["answer"])
        load_bill.assert_not_called()
        groq.assert_not_called()

    def test_history_analysis_requires_consent_and_no_bill_returns_empty_state(self) -> None:
        with (
            patch("backend.agent.nodes.load_confirmed_history") as load_history,
            patch("backend.agent.nodes.explainer.generate_assistant_response") as groq,
        ):
            consent_result = invoke_wattwise_graph(
                {
                    "question": "Analyze my consumption history.",
                    "connection_id": 11,
                    "database_path": "unused-test.db",
                }
            )
            load_history.assert_not_called()
            self.assertEqual(
                consent_result["tool_result"]["status"],
                "needs_consent",
            )
            self.assertIn(
                "Include a sanitized summary of saved history",
                consent_result["answer"],
            )

        with (
            patch("backend.agent.nodes.load_confirmed_history", return_value=[]),
            patch("backend.agent.nodes.explainer.generate_assistant_response") as groq,
        ):
            empty_result = invoke_wattwise_graph(
                {
                    "question": "Analyze my consumption history.",
                    "historical_context_consent": True,
                    "connection_id": 11,
                    "database_path": "unused-test.db",
                }
            )

        self.assertEqual(empty_result["tool_result"]["status"], "no_data")
        self.assertIn("No confirmed saved bill history", empty_result["answer"])
        groq.assert_not_called()

    def test_future_estimate_uses_prediction_and_requests_missing_rate(self) -> None:
        with (
            patch("backend.agent.nodes.load_confirmed_history", return_value=_HISTORY),
            patch("backend.agent.nodes.explainer.generate_assistant_response") as groq,
        ):
            result = invoke_wattwise_graph(
                {
                    "question": "Estimate my future bill next month.",
                    "historical_context_consent": True,
                    "connection_id": 11,
                    "database_path": "unused-test.db",
                }
            )

        self.assertEqual(result["tool_result"]["status"], "needs_rate")
        self.assertEqual(result["missing_information"], ["per_unit_rate"])
        self.assertIn("2026-04", result["answer"])
        self.assertIn("120.00 kWh", result["answer"])
        self.assertIn("not a guaranteed bill", result["answer"])
        groq.assert_not_called()


class CalculationNodeTests(unittest.TestCase):
    def test_calculation_uses_existing_python_calculator(self) -> None:
        with patch(
            "backend.agent.nodes.explainer.generate_assistant_response",
            return_value="This is an estimate based on your inputs.",
        ) as generate_response:
            result = invoke_wattwise_graph(
                {
                    "question": "Calculate my bill.",
                    "calculator_inputs": _CALCULATOR_INPUTS,
                }
            )

        self.assertEqual(result["calculator_result"]["electricity_charges"], 20.0)
        self.assertEqual(result["calculator_result"]["total_payable"], 25.0)
        self.assertEqual(
            result["answer"],
            "This is an estimate based on your inputs.",
        )
        generate_response.assert_called_once()
        self.assertEqual(
            generate_response.call_args.kwargs["calculation_result"]["total_payable"],
            25.0,
        )

    def test_missing_calculation_inputs_skip_groq(self) -> None:
        with patch(
            "backend.agent.nodes.explainer.generate_assistant_response"
        ) as generate_response:
            result = invoke_wattwise_graph(
                {"question": "Calculate my bill."}
            )

        self.assertIn("units consumed", result["error"])
        self.assertEqual(result["answer"], result["error"])
        generate_response.assert_not_called()

    def test_missing_calculation_inputs_are_requested_in_the_user_language(self) -> None:
        cases = (
            ("Mera bill ka hisaab kar dein.", "istamal shuda units"),
            ("میرے بجلی کے بل کا حساب کریں۔", "استعمال شدہ یونٹس"),
        )
        for question, expected_text in cases:
            with self.subTest(question=question):
                with patch(
                    "backend.agent.nodes.explainer.generate_assistant_response"
                ) as generate_response:
                    result = invoke_wattwise_graph({"question": question})

                self.assertEqual(result["tool_result"]["status"], "needs_inputs")
                self.assertIn(expected_text, result["answer"])
                generate_response.assert_not_called()

    def test_incomplete_and_invalid_calculation_inputs_skip_groq(self) -> None:
        invalid_inputs = (
            {},
            {**_CALCULATOR_INPUTS, "units_consumed": -1},
            {**_CALCULATOR_INPUTS, "per_unit_rate": "not a number"},
        )
        for calculator_inputs in invalid_inputs:
            with self.subTest(calculator_inputs=calculator_inputs):
                with patch(
                    "backend.agent.nodes.explainer.generate_assistant_response"
                ) as generate_response:
                    result = invoke_wattwise_graph(
                        {
                            "question": "Calculate my bill.",
                            "calculator_inputs": calculator_inputs,
                        }
                    )

                self.assertTrue(result.get("error"))
                self.assertEqual(result["answer"], result["error"])
                generate_response.assert_not_called()


class ResponseAndPrivacyTests(unittest.TestCase):
    def test_english_and_roman_urdu_responses_use_one_groq_call(self) -> None:
        cases = (
            (
                "Explain my bill in English.",
                "Your confirmed usage is 10 kWh.",
            ),
            (
                "Mera bill Roman Urdu mein samjha dein.",
                "Aap ka bill confirmed values par mabni hai.",
            ),
        )
        for question, expected_answer in cases:
            with self.subTest(question=question):
                client = _mock_client(expected_answer)
                with patch("backend.services.explainer.create_chat_client", return_value=client):
                    result = invoke_wattwise_graph(
                        {
                            "question": question,
                            "confirmed_bill_consent": True,
                            "confirmed_bill": _CONFIRMED_BILL,
                        }
                    )

                self.assertEqual(result["answer"], expected_answer)
                client.invoke.assert_called_once()
                messages = client.invoke.call_args.args[0]
                self.assertTrue(
                    any(
                        isinstance(message.content, str)
                        and (
                            "For this response, use English."
                            in message.content
                            if question == "Explain my bill in English."
                            else "use Roman Urdu written in Latin characters"
                            in message.content
                        )
                        for message in messages
                    )
                )

    def test_graph_context_excludes_unverified_ocr_and_personal_identifiers(self) -> None:
        client = _mock_client("The confirmed provider is Example Utility.")
        confirmed_bill = {
            "provider": {
                "value": "Example Utility",
                "verification_status": "user_confirmed",
                "source_line": "PRIVATE OCR source",
            },
            "due_date": {
                "value": None,
                "verification_status": "user_confirmed_missing",
                "source_line": "PRIVATE missing source",
            },
            "billing_month": {
                "value": "X" * 501,
                "verification_status": "user_confirmed",
                "source_line": "PRIVATE oversized source",
            },
            "taxes": {
                "value": 500,
                "verification_status": "unverified",
                "source_line": "PRIVATE unverified tax",
            },
            "account_number": {
                "value": "PRIVATE ACCOUNT",
                "verification_status": "user_confirmed",
            },
            "consumer_name": {
                "value": "PRIVATE NAME",
                "verification_status": "user_confirmed",
            },
            "raw_ocr_text": {
                "value": "PRIVATE RAW OCR",
                "verification_status": "user_confirmed",
            },
        }

        with patch("backend.services.explainer.create_chat_client", return_value=client):
            result = invoke_wattwise_graph(
                {
                    "question": "What due date did my uploaded bill show?",
                    "confirmed_bill_consent": True,
                    "confirmed_bill": confirmed_bill,
                }
            )

        safe_state = result["confirmed_bill"]
        self.assertEqual(
            set(safe_state),
            {"provider", "due_date", "billing_month"},
        )
        self.assertNotIn("source_line", repr(safe_state))
        sent_text = "\n".join(
            message.content
            for message in client.invoke.call_args.args[0]
            if isinstance(message.content, str)
        )
        self.assertIn("Example Utility", sent_text)
        self.assertIn("unavailable_bill_fields", sent_text)
        self.assertIn("billing_month", sent_text)
        for private_value in (
            "PRIVATE OCR source",
            "PRIVATE missing source",
            "PRIVATE unverified tax",
            "PRIVATE ACCOUNT",
            "PRIVATE NAME",
            "PRIVATE RAW OCR",
        ):
            self.assertNotIn(private_value, sent_text)
        self.assertEqual(result["answer"], "The confirmed provider is Example Utility.")
        client.invoke.assert_called_once()

    def test_historical_context_is_omitted_without_explicit_consent(self) -> None:
        client = _mock_client("No saved history was provided.")
        private_context = {
            "monthly_observations": [
                {
                    "period": "2026-01",
                    "consumption_kwh": 200,
                    "source_line": "PRIVATE OCR SOURCE",
                }
            ],
            "raw_ocr_text": "PRIVATE RAW OCR",
            "account_number": "PRIVATE ACCOUNT",
        }

        with patch("backend.services.explainer.create_chat_client", return_value=client):
            result = invoke_wattwise_graph(
                {
                    "question": "Explain my electricity use.",
                    "historical_context_consent": False,
                    "historical_context": private_context,
                }
            )

        self.assertIsNone(result["historical_context"])
        sent_text = "\n".join(
            message.content
            for message in client.invoke.call_args.args[0]
            if isinstance(message.content, str)
        )
        self.assertNotIn("consented_history", sent_text)
        self.assertNotIn("PRIVATE", sent_text)
        client.invoke.assert_called_once()

    def test_consented_history_is_allowlisted_before_reaching_ai_client(self) -> None:
        client = _mock_client("Your confirmed history shows 200 kWh.")
        historical_context = {
            "monthly_observations": [
                {
                    "period": "2026-01",
                    "consumption_kwh": 200,
                    "raw_ocr_text": "PRIVATE NESTED OCR",
                    "source_line": "PRIVATE SOURCE LINE",
                }
            ],
            "monthly_summary": {
                "observed_months": 1,
                "average_kwh": 200,
                "internal_missing_period_count": 0,
                "highest_period": "2026-01",
                "highest_kwh": 200,
                "lowest_period": "2026-01",
                "lowest_kwh": 200,
                "private_note": "PRIVATE SUMMARY NOTE",
            },
            "recommendations": [
                {"kind": "personalized", "code": "recent_usage_increase"}
            ],
            "future_bill_estimate": {
                "units_consumed_kwh": 200,
                "per_unit_rate": 2,
                "electricity_charges": 400,
                "fixed_charges": 0,
                "taxes": 0,
                "adjustments": 0,
                "total_payable": 400,
                "optional_amounts_supplied": {
                    "fixed_charges": False,
                    "taxes": False,
                    "adjustments": False,
                    "account_number": "PRIVATE ACCOUNT",
                },
                "account_number": "PRIVATE ACCOUNT",
            },
            "account_number": "PRIVATE ACCOUNT",
            "raw_ocr_text": "PRIVATE TOP LEVEL OCR",
        }

        with patch("backend.services.explainer.create_chat_client", return_value=client):
            result = invoke_wattwise_graph(
                {
                    "question": "Explain my saved usage.",
                    "historical_context_consent": True,
                    "historical_context": historical_context,
                }
            )

        self.assertEqual(result["answer"], "Your confirmed history shows 200 kWh.")
        sent_text = "\n".join(
            message.content
            for message in client.invoke.call_args.args[0]
            if isinstance(message.content, str)
        )
        self.assertIn('"period": "2026-01"', sent_text)
        self.assertIn('"consumption_kwh": 200.0', sent_text)
        self.assertIn('"taxes": false', sent_text)
        self.assertIn('"optional_amounts_supplied"', sent_text)
        for private_value in (
            "PRIVATE NESTED OCR",
            "PRIVATE SOURCE LINE",
            "PRIVATE SUMMARY NOTE",
            "PRIVATE ACCOUNT",
            "PRIVATE TOP LEVEL OCR",
        ):
            self.assertNotIn(private_value, sent_text)
        client.invoke.assert_called_once()

    def test_invalid_question_skips_groq(self) -> None:
        client = _mock_client()
        with patch("backend.services.explainer.create_chat_client", return_value=client):
            result = invoke_wattwise_graph({"question": " "})

        self.assertEqual(result["answer"], "Enter a question for WattWise.")
        client.invoke.assert_not_called()

    def test_api_error_is_returned_as_a_safe_workflow_error(self) -> None:
        with patch(
            "backend.agent.nodes.explainer.generate_assistant_response",
            side_effect=explainer.AssistantAPIError(
                "Groq is temporarily unavailable."
            ),
        ) as generate_response:
            result = invoke_wattwise_graph(
                {"question": "What does FPA mean?"}
            )

        self.assertEqual(result["error"], "Groq is temporarily unavailable.")
        self.assertEqual(result["answer"], result["error"])
        generate_response.assert_called_once()


if __name__ == "__main__":
    unittest.main()

