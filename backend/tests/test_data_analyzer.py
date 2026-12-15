import unittest

from backend.services.data_analyzer import analyze_consumption


def _record(period: str, consumption: object) -> dict[str, object]:
    return {
        "billing_period": period,
        "units_consumed_kwh": consumption,
    }


class ConsumptionAnalysisTests(unittest.TestCase):
    def test_empty_history_returns_no_invented_statistics(self) -> None:
        result = analyze_consumption([])

        self.assertEqual(result["total_saved_bills"], 0)
        self.assertIsNone(result["average_monthly_consumption_kwh"])
        self.assertIsNone(result["highest_consumption"])
        self.assertIsNone(result["lowest_consumption"])
        self.assertEqual(result["chronological_consumption"], [])
        self.assertEqual(result["monthly_summaries"], [])
        self.assertEqual(result["monthly_trend_data"], [])
        self.assertEqual(result["month_to_month_changes"], [])
        self.assertEqual(result["missing_periods"], [])
        self.assertEqual(result["yearly_summaries"], [])

    def test_single_zero_consumption_record_is_supported(self) -> None:
        result = analyze_consumption([_record("2026-01", 0)])

        self.assertEqual(result["total_saved_bills"], 1)
        self.assertEqual(result["average_monthly_consumption_kwh"], 0.0)
        self.assertEqual(result["highest_consumption"]["units_consumed_kwh"], 0.0)
        self.assertEqual(result["lowest_consumption"]["billing_period"], "2026-01")
        self.assertEqual(result["month_to_month_changes"], [])
        self.assertEqual(result["yearly_summaries"][0]["observed_months"], 1)
        self.assertFalse(result["yearly_summaries"][0]["is_complete_year"])

    def test_statistics_and_changes_use_only_consecutive_months(self) -> None:
        result = analyze_consumption(
            [
                _record("2026-04", 0),
                _record("2026-01", 100),
                _record("2026-03", 180),
            ]
        )

        self.assertEqual(result["total_saved_bills"], 3)
        self.assertAlmostEqual(
            result["average_monthly_consumption_kwh"],
            280 / 3,
        )
        self.assertEqual(
            result["highest_consumption"]["billing_period"],
            "2026-03",
        )
        self.assertEqual(
            result["lowest_consumption"]["billing_period"],
            "2026-04",
        )
        self.assertEqual(result["missing_periods"], ["2026-02"])
        self.assertEqual(
            result["monthly_trend_data"],
            [
                {
                    "billing_period": "2026-01",
                    "units_consumed_kwh": 100.0,
                    "observed": True,
                },
                {
                    "billing_period": "2026-02",
                    "units_consumed_kwh": None,
                    "observed": False,
                },
                {
                    "billing_period": "2026-03",
                    "units_consumed_kwh": 180.0,
                    "observed": True,
                },
                {
                    "billing_period": "2026-04",
                    "units_consumed_kwh": 0.0,
                    "observed": True,
                },
            ],
        )
        self.assertEqual(
            [
                summary["comparison_status"]
                for summary in result["monthly_summaries"]
            ],
            ["no_previous_period", "missing_periods", "compared"],
        )
        self.assertEqual(
            result["monthly_summaries"][2]["change_from_previous_kwh"],
            -180.0,
        )
        self.assertEqual(
            result["monthly_summaries"][2]["change_from_previous_percent"],
            -100.0,
        )
        self.assertEqual(
            result["month_to_month_changes"],
            [
                {
                    "from_period": "2026-03",
                    "to_period": "2026-04",
                    "change_kwh": -180.0,
                    "change_percent": -100.0,
                }
            ],
        )
        self.assertEqual(
            [
                item["billing_period"]
                for item in result["chronological_consumption"]
            ],
            ["2026-01", "2026-03", "2026-04"],
        )

    def test_percentage_change_is_unavailable_after_zero_consumption(self) -> None:
        result = analyze_consumption(
            [_record("2026-01", 0), _record("2026-02", 25)]
        )

        self.assertIsNone(
            result["month_to_month_changes"][0]["change_percent"]
        )
        self.assertEqual(
            result["monthly_summaries"][1]["comparison_status"],
            "previous_month_zero",
        )
        self.assertEqual(
            result["monthly_summaries"][1]["change_from_previous_kwh"],
            25.0,
        )
        self.assertIsNone(
            result["monthly_summaries"][1]["change_from_previous_percent"]
        )

    def test_three_consecutive_months_have_two_valid_comparisons(self) -> None:
        result = analyze_consumption(
            [
                _record("2026-01", 100),
                _record("2026-02", 150),
                _record("2026-03", 120),
            ]
        )

        self.assertEqual(len(result["month_to_month_changes"]), 2)
        self.assertEqual(
            [change["change_kwh"] for change in result["month_to_month_changes"]],
            [50.0, -30.0],
        )
        self.assertEqual(
            [
                change["change_percent"]
                for change in result["month_to_month_changes"]
            ],
            [50.0, -20.0],
        )

    def test_yearly_analytics_label_complete_and_partial_years(self) -> None:
        records = [
            _record(f"2025-{month:02d}", 100 + month)
            for month in range(1, 13)
        ]
        records.extend(
            [
                _record("2026-01", 200),
                _record("2026-03", 300),
            ]
        )

        result = analyze_consumption(records)
        yearly = result["yearly_summaries"]

        self.assertEqual(
            [summary["year"] for summary in yearly],
            ["2025", "2026"],
        )
        self.assertTrue(yearly[0]["is_complete_year"])
        self.assertEqual(yearly[0]["observed_months"], 12)
        self.assertEqual(yearly[0]["total_observed_consumption_kwh"], 1278.0)
        self.assertEqual(
            yearly[0]["average_observed_monthly_consumption_kwh"],
            106.5,
        )
        self.assertEqual(yearly[0]["unobserved_periods"], [])

        partial_year = yearly[1]
        self.assertFalse(partial_year["is_complete_year"])
        self.assertEqual(partial_year["observed_months"], 2)
        self.assertEqual(partial_year["total_observed_consumption_kwh"], 500.0)
        self.assertEqual(
            partial_year["average_observed_monthly_consumption_kwh"],
            250.0,
        )
        self.assertEqual(
            partial_year["highest_consumption"]["billing_period"],
            "2026-03",
        )
        self.assertEqual(
            partial_year["lowest_consumption"]["billing_period"],
            "2026-01",
        )
        self.assertIn("2026-02", partial_year["unobserved_periods"])
        self.assertEqual(len(partial_year["unobserved_periods"]), 10)
        self.assertIn("Partial year", partial_year["status"])

    def test_unconfirmed_records_are_excluded(self) -> None:
        result = analyze_consumption(
            [
                _record("2026-01", 100),
                {
                    **_record("2026-02", 500),
                    "verification_status": "unverified",
                },
            ]
        )

        self.assertEqual(result["total_saved_bills"], 1)
        self.assertEqual(
            result["chronological_consumption"][0]["billing_period"],
            "2026-01",
        )
        self.assertEqual(result["yearly_summaries"][0]["observed_months"], 1)

    def test_duplicate_periods_and_negative_usage_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate"):
            analyze_consumption(
                [_record("2026-01", 10), _record("January 2026", 20)]
            )
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            analyze_consumption([_record("2026-01", -1)])

    def test_invalid_periods_and_consumption_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Billing period"):
            analyze_consumption([_record("not a month", 10)])

        for value in (float("nan"), float("inf"), "not numeric", True):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    analyze_consumption([_record("2026-01", value)])

    def test_unrepresentable_aggregate_values_are_rejected(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "outside the supported numeric range",
        ):
            analyze_consumption(
                [_record("2026-01", 1e308), _record("2026-02", 1e308)]
            )
        with self.assertRaisesRegex(
            ValueError,
            "outside the supported numeric range",
        ):
            analyze_consumption(
                [_record("2026-01", 1e-300), _record("2026-02", 1e300)]
            )


if __name__ == "__main__":
    unittest.main()
