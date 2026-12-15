import unittest

from backend.services.future_bill import estimate_future_bill
from backend.services.predictor import predict_next_month_consumption


def _prediction(
    units: object = 200,
    *,
    status: str = "predicted",
) -> dict[str, object]:
    return {
        "status": status,
        "predicted_consumption_kwh": units,
    }


class FutureBillEstimateTests(unittest.TestCase):
    def test_energy_charges_fixed_charges_taxes_and_negative_adjustment(self) -> None:
        estimate = estimate_future_bill(
            _prediction(200),
            per_unit_rate=3.5,
            fixed_charges=40,
            taxes=15,
            adjustments=-5,
        )

        self.assertEqual(estimate["units_consumed_kwh"], 200.0)
        self.assertEqual(estimate["electricity_charges"], 700.0)
        self.assertEqual(estimate["fixed_charges"], 40.0)
        self.assertEqual(estimate["taxes"], 15.0)
        self.assertEqual(estimate["adjustments"], -5.0)
        self.assertEqual(estimate["total_payable"], 750.0)

    def test_positive_adjustment_is_included_in_total(self) -> None:
        estimate = estimate_future_bill(
            _prediction(100),
            per_unit_rate=2,
            adjustments=12.5,
        )

        self.assertEqual(estimate["electricity_charges"], 200.0)
        self.assertEqual(estimate["adjustments"], 12.5)
        self.assertEqual(estimate["total_payable"], 212.5)

    def test_missing_optional_charges_are_excluded_as_zero(self) -> None:
        estimate = estimate_future_bill(
            _prediction(50),
            per_unit_rate=4,
        )

        self.assertEqual(estimate["electricity_charges"], 200.0)
        self.assertEqual(estimate["fixed_charges"], 0.0)
        self.assertEqual(estimate["taxes"], 0.0)
        self.assertEqual(estimate["adjustments"], 0.0)
        self.assertEqual(estimate["total_payable"], 200.0)

    def test_rate_is_required_and_invalid_rates_are_rejected(self) -> None:
        for rate in (None, -1, "3.5", float("nan")):
            with self.subTest(rate=rate):
                with self.assertRaises((TypeError, ValueError)):
                    estimate_future_bill(
                        _prediction(),
                        per_unit_rate=rate,
                    )

    def test_invalid_optional_amount_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            estimate_future_bill(
                _prediction(),
                per_unit_rate=3,
                taxes="10",
            )
        with self.assertRaisesRegex(ValueError, "Fixed charges"):
            estimate_future_bill(
                _prediction(),
                per_unit_rate=3,
                fixed_charges=-1,
            )

    def test_missing_or_unavailable_prediction_is_rejected(self) -> None:
        no_prediction = predict_next_month_consumption([])
        with self.assertRaisesRegex(ValueError, "requires an available"):
            estimate_future_bill(no_prediction, per_unit_rate=3)
        with self.assertRaisesRegex(ValueError, "Predicted consumption"):
            estimate_future_bill(
                _prediction(None),
                per_unit_rate=3,
            )

    def test_no_default_rate_or_tax_is_assumed(self) -> None:
        with self.assertRaisesRegex(ValueError, "Per-unit rate is required"):
            estimate_future_bill(_prediction(), per_unit_rate=None)

        estimate = estimate_future_bill(_prediction(), per_unit_rate=2)
        self.assertEqual(estimate["per_unit_rate"], 2.0)
        self.assertEqual(estimate["taxes"], 0.0)


if __name__ == "__main__":
    unittest.main()
