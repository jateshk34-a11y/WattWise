import unittest

from backend.services.bill_comparison import compare_bills


def _record(
    period: str,
    consumption: object,
    *,
    provider: str | None = "Example Utility",
    electricity_charges: object = None,
    total_payable: object = None,
    verification_status: str | None = None,
) -> dict[str, object]:
    record: dict[str, object] = {
        "billing_period": period,
        "units_consumed_kwh": consumption,
        "provider": provider,
        "electricity_charges": electricity_charges,
        "total_payable": total_payable,
    }
    if verification_status is not None:
        record["verification_status"] = verification_status
    return record


class BillComparisonTests(unittest.TestCase):
    def test_consecutive_bills_compare_confirmed_values(self) -> None:
        result = compare_bills(
            _record(
                "2026-01",
                100,
                electricity_charges=2000,
                total_payable=2500,
            ),
            _record(
                "2026-02",
                125,
                electricity_charges=2750,
                total_payable=3300,
            ),
        )

        self.assertTrue(result["periods_consecutive"])
        self.assertEqual(result["previous_period"], "2026-01")
        self.assertEqual(result["current_period"], "2026-02")
        self.assertEqual(result["consumption_difference_kwh"], 25.0)
        self.assertEqual(result["consumption_percentage_change"], 25.0)
        self.assertEqual(result["electricity_charges_difference"], 750.0)
        self.assertEqual(result["total_payable_difference"], 800.0)
        self.assertEqual(result["provider_status"], "same")
        self.assertIsNone(result["provider_warning"])

    def test_nonconsecutive_and_different_provider_limitations_are_reported(self) -> None:
        result = compare_bills(
            _record("2026-01", 100, provider="Provider A"),
            _record("2026-04", 150, provider="Provider B"),
        )

        self.assertFalse(result["periods_consecutive"])
        self.assertEqual(result["provider_status"], "different")
        self.assertIn("tariffs", result["provider_warning"])
        self.assertEqual(result["consumption_difference_kwh"], 50.0)

    def test_missing_optional_amounts_remain_unavailable(self) -> None:
        result = compare_bills(
            _record("2026-01", 100, electricity_charges=1000),
            _record("2026-02", 110, total_payable=1300),
        )

        self.assertIsNone(result["electricity_charges_difference"])
        self.assertIsNone(result["total_payable_difference"])

    def test_zero_previous_consumption_has_no_percentage_change(self) -> None:
        result = compare_bills(
            _record("2026-01", 0),
            _record("2026-02", 10),
        )

        self.assertEqual(result["consumption_difference_kwh"], 10.0)
        self.assertIsNone(result["consumption_percentage_change"])

    def test_missing_provider_is_reported_as_unknown(self) -> None:
        result = compare_bills(
            _record("2026-01", 100, provider=None),
            _record("2026-02", 110),
        )

        self.assertEqual(result["provider_status"], "unknown")
        self.assertIn("cannot be verified", result["provider_warning"])

    def test_invalid_periods_values_and_unconfirmed_records_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Billing period"):
            compare_bills(
                _record("invalid", 100),
                _record("2026-02", 110),
            )
        with self.assertRaises((TypeError, ValueError)):
            compare_bills(
                _record("2026-01", -1),
                _record("2026-02", 110),
            )
        with self.assertRaisesRegex(ValueError, "confirmed saved records"):
            compare_bills(
                _record(
                    "2026-01",
                    100,
                    verification_status="unverified",
                ),
                _record("2026-02", 110),
            )

    def test_current_period_must_follow_previous_period(self) -> None:
        with self.assertRaisesRegex(ValueError, "must follow"):
            compare_bills(
                _record("2026-02", 100),
                _record("2026-01", 110),
            )


if __name__ == "__main__":
    unittest.main()
