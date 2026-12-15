import unittest
from tempfile import TemporaryDirectory
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import Runnable
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from backend.agent.supervisor import (
    RoutingDecision,
    _agent_prompt,
    build_tools,
    execute_assistant_request,
    sanitize_question,
)


class FakeRouter:
    def __init__(self, model):
        self.model = model

    def invoke(self, messages, config=None):
        question = next((m.content for m in reversed(messages) if isinstance(m, HumanMessage)), "")
        agent = "energy_insights" if any(w in question.casefold() for w in ("save energy", "recommend", "predict", "future estimate")) else "bill_analysis"
        self.model.supervisor_seen.append([m.content for m in messages if isinstance(m, HumanMessage)])
        return RoutingDecision(agent=agent, rationale="Test supervisor routing")


class FakeBoundModel(Runnable):
    def __init__(self, model, tools):
        self.model = model
        self.tools = tools

    def invoke(self, messages, config=None, **kwargs):
        previous_tool = next((m for m in reversed(messages) if isinstance(m, ToolMessage)), None)
        if previous_tool:
            return AIMessage(content=f"Tool {previous_tool.name} returned {previous_tool.content}")
        if self.model.call_tool and self.tools:
            tool = self.tools[0]
            args = {
                "calculate_bill": {
                    "units_consumed_kwh": 10,
                    "per_unit_rate": 2,
                    "fixed_charges": 3,
                    "taxes": 1,
                    "adjustments": 0,
                },
            }.get(tool.name, {})
            if self.model.call_tool == "fail" and tool.name == "calculate_bill":
                args["units_consumed_kwh"] = -10
            return AIMessage(content="", tool_calls=[{
                "name": tool.name, "args": args, "id": "qa-call-1", "type": "tool_call",
            }])
        human = next((m.content for m in reversed(messages) if isinstance(m, HumanMessage)), "")
        return AIMessage(content=f"Answered: {human}")


class FakeModel:
    def __init__(self, call_tool=False):
        self.call_tool = call_tool
        self.supervisor_seen = []

    def with_structured_output(self, schema):
        assert schema is RoutingDecision
        return FakeRouter(self)

    def bind_tools(self, tools):
        return FakeBoundModel(self, tools)


class SupervisorAgentTests(unittest.TestCase):
    def test_agent_prompt_blocks_unsupported_comparisons_and_unverified_math(self):
        prompt = _agent_prompt("Energy Insights Agent", {
            "bill_consent": True,
            "historical_consent": True,
        })
        self.assertIn("Do not cite national or household averages", prompt)
        self.assertIn("Do not do mental arithmetic", prompt)
        self.assertIn("Predictions and future bill calculations are estimates", prompt)
        self.assertIn("prior assistant messages only as conversation context", prompt)

    def test_personalized_answer_is_withheld_when_no_relevant_tool_ran(self):
        result = self.run_request(
            MemorySaver(), "Give a recommendation based on my saved usage history",
            model=FakeModel(), history_consent=True, connection_id=1,
        )
        self.assertEqual(result["workflow_status"], "partial")
        self.assertEqual(result["executed_tools"], [])
        self.assertIn("couldn't verify", result["answer"])
        self.assertIn("no personalized result", result["error"])

    def run_request(self, saver, question, thread_id=None, *, model=None, history_consent=False, connection_id=None):
        return execute_assistant_request(
            saver,
            question=question,
            thread_id=thread_id or str(uuid4()),
            connection_id=connection_id,
            historical_consent=history_consent,
            confirmed_bill=None,
            bill_consent=False,
            calculation_inputs=None,
            database_path=":memory:",
            model=model,
        )

    def test_supervisor_routes_bill_and_energy_requests_to_specialists(self):
        model = FakeModel()
        saver = MemorySaver()
        bill = self.run_request(saver, "Explain my bill", model=model)
        insight = self.run_request(saver, "Recommend ways to save energy", model=model)
        self.assertEqual(bill["selected_agent"], "bill_analysis")
        self.assertEqual(insight["selected_agent"], "energy_insights")
        self.assertEqual(bill["workflow_status"], "partial")
        self.assertEqual(insight["workflow_status"], "partial")
        self.assertIn("couldn't verify", bill["answer"])
        self.assertIn("couldn't verify", insight["answer"])

    def test_bill_analysis_executes_existing_calculator_tool(self):
        model = FakeModel(call_tool=True)
        result = self.run_request(MemorySaver(), "Calculate this bill", model=model)
        self.assertEqual(result["selected_agent"], "bill_analysis")
        self.assertIn("calculate_bill", result["executed_tools"])
        self.assertIn('"total_payable": 24.0', result["answer"])

    def test_tool_failure_returns_partial_status_instead_of_claiming_success(self):
        result = self.run_request(MemorySaver(), "Calculate this bill", model=FakeModel(call_tool="fail"))
        self.assertEqual(result["workflow_status"], "partial")
        self.assertEqual(result["error"], "One or more selected-agent tools failed.")
        self.assertIn("calculate_bill", result["executed_tools"])

    def test_sensitive_numbers_are_redacted_before_checkpointing(self):
        saver = MemorySaver()
        thread_id = str(uuid4())
        result = self.run_request(saver, "Explain account number 123456789 and bill", thread_id, model=FakeModel())
        snapshot = saver.get_tuple({"configurable": {"thread_id": thread_id}})
        persisted = repr(snapshot.checkpoint)
        self.assertNotIn("123456789", persisted)
        self.assertIn("[redacted", persisted)
        self.assertEqual(result["workflow_status"], "partial")
        self.assertIn("couldn't verify", result["answer"])

    def test_thread_memory_continues_and_isolated(self):
        saver = MemorySaver()
        model = FakeModel()
        shared = str(uuid4())
        isolated = str(uuid4())
        self.run_request(saver, "first context question", shared, model=model)
        self.run_request(saver, "second context question", shared, model=model)
        self.run_request(saver, "separate thread question", isolated, model=model)
        self.assertTrue(any("first context question" in seen and "second context question" in seen for seen in model.supervisor_seen))
        isolated_view = model.supervisor_seen[-1]
        self.assertNotIn("first context question", isolated_view)
        self.assertIn("separate thread question", isolated_view)

    def test_sqlite_checkpointer_persists_conversation_across_connections(self):
        with TemporaryDirectory() as directory:
            path = f"{directory}/assistant.sqlite3"
            thread = str(uuid4())
            model = FakeModel()
            with SqliteSaver.from_conn_string(path) as first_saver:
                first_saver.setup()
                self.run_request(first_saver, "persisted first question", thread, model=model)
            with SqliteSaver.from_conn_string(path) as second_saver:
                second_saver.setup()
                self.run_request(second_saver, "continued second question", thread, model=model)
            self.assertTrue(any(
                "persisted first question" in seen and "continued second question" in seen
                for seen in model.supervisor_seen
            ))

    def test_calculator_tool_uses_existing_service_and_exact_inputs(self):
        tool = next(t for t in build_tools(
            "bill_analysis", connection_id=None, historical_consent=False,
            confirmed_bill=None, bill_consent=False, calculation_inputs=None,
            database_path=":memory:",
        ) if t.name == "calculate_bill")
        self.assertEqual(tool.invoke({
            "units_consumed_kwh": 12.5, "per_unit_rate": 2.1,
            "fixed_charges": 10, "taxes": 0, "adjustments": -1,
        })["total_payable"], 35.25)

    def test_history_tools_block_without_consent(self):
        tools = build_tools(
            "energy_insights", connection_id=1, historical_consent=False,
            confirmed_bill=None, bill_consent=False, calculation_inputs=None,
            database_path=":memory:",
        )
        tool = next(t for t in tools if t.name == "get_energy_recommendations")
        self.assertIn("not shared", tool.invoke({}))

    def test_invalid_request_is_rejected_before_model_routing(self):
        with self.assertRaises(ValueError):
            self.run_request(MemorySaver(), "  ", model=FakeModel())
        self.assertEqual(sanitize_question("Consumer Number: AB123456789"), "[redacted identifier]")


if __name__ == "__main__":
    unittest.main()

