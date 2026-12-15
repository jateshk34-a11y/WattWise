import math
import unittest
from decimal import Decimal

from backend.services.calculator import (
    calculate_adjustments,
    calculate_bill,
    calculate_electricity_charges,
    calculate_fixed_charges,
    calculate_taxes,
    calculate_total_bill,
)


class CalculatorTests(unittest.TestCase):
    def test_bill_returns_itemized_breakdown_and_total(self) -> None:
        bill = calculate_bill(
            units_consumed=100,
            per_unit_rate=3.5,
            fixed_charges=40,
            taxes=15,
            adjustments=-5,
        )

        self.assertEqual(
            bill,
            {
                "units_consumed_kwh": 100.0,
                "per_unit_rate": 3.5,
                "electricity_charges": 350.0,
                "fixed_charges": 40.0,
                "taxes": 15.0,
                "adjustments": -5.0,
                "total_payable": 400.0,
            },
        )

    def test_zero_consumption_is_supported(self) -> None:
        bill = calculate_bill(0, 3.5, 40, 15, 0)

        self.assertEqual(bill["electricity_charges"], 0.0)
        self.assertEqual(bill["total_payable"], 55.0)

    def test_decimal_inputs_avoid_binary_float_artifacts(self) -> None:
        charges = calculate_electricity_charges(Decimal("0.1"), Decimal("0.2"))

        self.assertEqual(charges, 0.02)

    def test_individual_component_functions(self) -> None:
        self.assertEqual(calculate_fixed_charges(12), 12.0)
        self.assertEqual(calculate_taxes(8.5), 8.5)
        self.assertEqual(calculate_adjustments(-3), -3.0)
        self.assertEqual(calculate_total_bill(10, 12, 8.5, -3), 27.5)

    def test_missing_values_are_rejected(self) -> None:
        for missing_field in range(5):
            values = [10, 2, 3, 4, 0]
            values[missing_field] = None
            with self.subTest(field=missing_field):
                with self.assertRaisesRegex(ValueError, "is required"):
                    calculate_bill(*values)

    def test_negative_units_and_unit_rate_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Units consumed"):
            calculate_electricity_charges(-1, 2)
        with self.assertRaisesRegex(ValueError, "Per-unit rate"):
            calculate_electricity_charges(1, -2)

    def test_negative_fixed_charges_and_taxes_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Fixed charges"):
            calculate_fixed_charges(-1)
        with self.assertRaisesRegex(ValueError, "Taxes"):
            calculate_taxes(-1)

    def test_invalid_types_are_rejected(self) -> None:
        for invalid_value in ("100", True, 1 + 2j):
            with self.subTest(value=invalid_value):
                with self.assertRaises(TypeError):
                    calculate_electricity_charges(invalid_value, 2)

    def test_non_finite_values_are_rejected(self) -> None:
        for invalid_value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=invalid_value):
                with self.assertRaisesRegex(ValueError, "finite"):
                    calculate_electricity_charges(invalid_value, 2)

    def test_overflowing_result_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            calculate_electricity_charges(1e308, 1e308)
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            calculate_electricity_charges(Decimal("1e999999"), 10)


if __name__ == "__main__":
    unittest.main()
