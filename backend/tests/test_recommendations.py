import unittest

from backend.services.recommendations import generate_recommendations


def _record(period: str, consumption: object) -> dict[str, object]:
    return {
        "billing_period": period,
        "units_consumed_kwh": consumption,
    }


class RecommendationTests(unittest.TestCase):
    def test_empty_history_returns_general_tips_and_insufficient_status(self) -> None:
        result = generate_recommendations([])

        self.assertEqual(result["personalized_observations"], [])
        self.assertTrue(result["general_suggestions"])
        self.assertTrue(
            all(item["kind"] == "general" for item in result["general_suggestions"])
        )
        self.assertIn("No confirmed", result["history_status"])

    def test_consecutive_increase_and_decrease_are_personalized(self) -> None:
        increase = generate_recommendations(
            [_record("2026-01", 100), _record("2026-02", 130)]
        )
        decrease = generate_recommendations(
            [_record("2026-01", 130), _record("2026-02", 100)]
        )

        self.assertIn(
            "increased by 30.00 kWh",
            increase["personalized_observations"][0]["message"],
        )
        self.assertIn(
            "decreased by 30.00 kWh",
            decrease["personalized_observations"][0]["message"],
        )
        self.assertIn(
            "does not identify the cause",
            increase["personalized_observations"][0]["reason"],
        )

    def test_gaps_do_not_produce_a_month_to_month_alert(self) -> None:
        result = generate_recommendations(
            [_record("2026-01", 100), _record("2026-03", 200)]
        )

        self.assertEqual(result["personalized_observations"], [])
        self.assertIn("not consecutive", result["history_status"])

    def test_high_usage_compares_latest_month_to_three_consecutive_months(self) -> None:
        result = generate_recommendations(
            [
                _record("2026-01", 100),
                _record("2026-02", 100),
                _record("2026-03", 100),
                _record("2026-04", 160),
            ]
        )

        titles = [item["title"] for item in result["personalized_observations"]]
        self.assertIn("Recent usage increased", titles)
        high_usage = next(
            item
            for item in result["personalized_observations"]
            if item["title"] == "Above your recent consumption baseline"
        )
        self.assertIn("160.00 kWh", high_usage["message"])
        self.assertIn("100.00 kWh average", high_usage["message"])
        self.assertIn("not an external", high_usage["reason"])

    def test_zero_baseline_and_unconfirmed_values_are_handled(self) -> None:
        result = generate_recommendations(
            [
                _record("2026-01", 0),
                _record("2026-02", 10),
                {
                    **_record("2026-03", 999),
                    "verification_status": "unverified",
                },
            ]
        )

        self.assertEqual(len(result["personalized_observations"]), 1)
        self.assertIn(
            "increased by 10.00 kWh",
            result["personalized_observations"][0]["message"],
        )
        self.assertNotIn(
            "999",
            repr(result["personalized_observations"]),
        )

    def test_general_tips_make_no_tariff_or_savings_claims(self) -> None:
        result = generate_recommendations([])
        suggestions = repr(result["general_suggestions"]).lower()

        self.assertNotIn("tariff is ", suggestions)
        self.assertNotIn("tax rate is ", suggestions)
        self.assertNotIn("save $", suggestions)
        self.assertNotIn("save rs", suggestions)


if __name__ == "__main__":
    unittest.main()
