import unittest

from backend.services.predictor import predict_next_month_consumption


def _record(
    period: str,
    consumption: object,
    verification_status: str | None = None,
) -> dict[str, object]:
    record: dict[str, object] = {
        "billing_period": period,
        "units_consumed_kwh": consumption,
    }
    if verification_status is not None:
        record["verification_status"] = verification_status
    return record


class ConsumptionPredictionTests(unittest.TestCase):
    def test_fewer_than_three_records_does_not_predict(self) -> None:
        result = predict_next_month_consumption(
            [_record("2026-01", 100), _record("2026-02", 120)]
        )

        self.assertEqual(result["status"], "insufficient_records")
        self.assertEqual(result["valid_months"], 2)
        self.assertEqual(result["additional_records_needed"], 1)
        self.assertEqual(result["additional_consecutive_months_needed"], 1)
        self.assertIsNone(result["predicted_consumption_kwh"])

    def test_exactly_three_consecutive_records_predict_their_average(self) -> None:
        result = predict_next_month_consumption(
            [
                _record("2026-01", 100),
                _record("2026-02", 200),
                _record("2026-03", 300),
            ]
        )

        self.assertEqual(result["status"], "predicted")
        self.assertEqual(result["predicted_period"], "2026-04")
        self.assertEqual(result["predicted_consumption_kwh"], 200.0)
        self.assertEqual(
            result["historical_months_used"],
            ["2026-01", "2026-02", "2026-03"],
        )
        self.assertIn("mean", result["method"].lower())
        self.assertIn("estimate", result["reliability_warning"].lower())
        self.assertIn("not a guaranteed", result["reliability_warning"].lower())

    def test_more_records_use_only_the_latest_three_consecutive_months(self) -> None:
        result = predict_next_month_consumption(
            [
                _record("2025-12", 10),
                _record("2026-01", 20),
                _record("2026-02", 30),
                _record("2026-03", 60),
                _record("2026-04", 90),
            ]
        )

        self.assertEqual(result["predicted_consumption_kwh"], 60.0)
        self.assertEqual(
            result["historical_months_used"],
            ["2026-02", "2026-03", "2026-04"],
        )
        self.assertEqual(result["predicted_period"], "2026-05")

    def test_missing_latest_months_are_not_treated_as_consecutive(self) -> None:
        result = predict_next_month_consumption(
            [
                _record("2026-01", 100),
                _record("2026-03", 300),
                _record("2026-04", 400),
            ]
        )

        self.assertEqual(result["status"], "insufficient_consecutive_records")
        self.assertEqual(result["valid_months"], 3)
        self.assertEqual(result["additional_records_needed"], 0)
        self.assertEqual(result["additional_consecutive_months_needed"], 1)
        self.assertIsNone(result["predicted_period"])
        self.assertIsNone(result["predicted_consumption_kwh"])
        self.assertIn("No missing month is filled", result["explanation"])

    def test_old_gap_does_not_prevent_a_latest_consecutive_window(self) -> None:
        result = predict_next_month_consumption(
            [
                _record("2026-01", 20),
                _record("2026-03", 60),
                _record("2026-04", 90),
                _record("2026-05", 120),
            ]
        )

        self.assertEqual(result["status"], "predicted")
        self.assertEqual(result["predicted_consumption_kwh"], 90.0)
        self.assertEqual(
            result["historical_months_used"],
            ["2026-03", "2026-04", "2026-05"],
        )

    def test_zero_consumption_produces_a_zero_estimate(self) -> None:
        result = predict_next_month_consumption(
            [
                _record("2026-01", 0),
                _record("2026-02", 0),
                _record("2026-03", 0),
            ]
        )

        self.assertEqual(result["status"], "predicted")
        self.assertEqual(result["predicted_consumption_kwh"], 0.0)

    def test_negative_and_invalid_values_are_rejected(self) -> None:
        for value in (-1, float("nan"), float("inf"), "not numeric", True):
            with self.subTest(value=value):
                with self.assertRaises((TypeError, ValueError)):
                    predict_next_month_consumption(
                        [
                            _record("2026-01", 10),
                            _record("2026-02", 20),
                            _record("2026-03", value),
                        ]
                    )

    def test_invalid_periods_and_duplicate_months_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Billing period"):
            predict_next_month_consumption(
                [
                    _record("2026-01", 10),
                    _record("2026-02", 20),
                    _record("invalid", 30),
                ]
            )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            predict_next_month_consumption(
                [
                    _record("2026-01", 10),
                    _record("2026-02", 20),
                    _record("March 2026", 30),
                    _record("2026-03", 40),
                ]
            )

    def test_unconfirmed_records_are_excluded(self) -> None:
        result = predict_next_month_consumption(
            [
                _record("2026-01", 100),
                _record("2026-02", 200),
                _record("2026-03", -1, verification_status="unverified"),
            ]
        )

        self.assertEqual(result["valid_months"], 2)
        self.assertEqual(result["status"], "insufficient_records")
        self.assertIsNone(result["predicted_consumption_kwh"])


if __name__ == "__main__":
    unittest.main()
