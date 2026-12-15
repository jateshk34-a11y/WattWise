from datetime import date
from io import BytesIO
import unittest

from pypdf import PdfReader

from backend.services.bill_comparison import compare_bills
from backend.services.future_bill import estimate_future_bill
from backend.services.pdf_report import PDFReportError, generate_pdf_report
from backend.services.predictor import predict_next_month_consumption


def _record(period: str, consumption: float, **fields: object) -> dict[str, object]:
    return {
        "billing_period": period,
        "units_consumed_kwh": consumption,
        "provider": "Example Utility",
        "electricity_charges": consumption * 20,
        "fixed_charges": 100,
        "taxes": None,
        "adjustments": None,
        "total_payable": consumption * 20 + 100,
        **fields,
    }


class PDFReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.history = [
            _record("2025-12", 100),
            _record("2026-01", 120),
            _record("2026-02", 140),
        ]
        self.prediction = predict_next_month_consumption(self.history)
        self.comparison = compare_bills(self.history[1], self.history[2])
        self.future_estimate = estimate_future_bill(
            self.prediction,
            per_unit_rate=22,
            fixed_charges=100,
            taxes=None,
            adjustments=-15,
        )
        self.optional_inputs = {
            "fixed_charges": True,
            "taxes": False,
            "adjustments": True,
        }

    def test_generates_valid_pdf_with_analytics_comparison_and_estimates(self) -> None:
        result = generate_pdf_report(
            self.history[-1],
            self.history,
            comparison=self.comparison,
            prediction=self.prediction,
            future_estimate=self.future_estimate,
            future_estimate_optional_inputs=self.optional_inputs,
            report_date=date(2026, 3, 10),
        )

        self.assertTrue(result.startswith(b"%PDF-"))
        reader = PdfReader(BytesIO(result))
        self.assertGreaterEqual(len(reader.pages), 2)
        report_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        for expected in (
            "WattWise",
            "2026-02",
            "Confirmed monthly consumption details",
            "2025 (partial",
            "Saved bill comparison",
            "Consumption prediction (estimate)",
            "Estimated Future Electricity Bill",
            "User-provided fixed charges",
            "not supplied; excluded (0.00 included)",
            "User-provided adjustments",
            "Smart saving recommendations",
            "Limitations",
            "Blank optional charges",
        ):
            self.assertIn(expected, report_text)

    def test_pdf_ignores_private_and_unrecognized_record_fields(self) -> None:
        private_values = (
            "PRIVATE OCR CONTENT",
            "PRIVATE SOURCE LINE",
            "PRIVATE ACCOUNT ID",
            "PRIVATE CUSTOMER NAME",
            "PRIVATE API SECRET",
        )
        history = [
            {
                **record,
                "raw_ocr_text": private_values[0],
                "source_line": private_values[1],
                "account_number": private_values[2],
                "consumer_name": private_values[3],
                "api_key": private_values[4],
            }
            for record in self.history
        ]
        result = generate_pdf_report(
            history[-1],
            history,
            prediction=self.prediction,
            report_date=date(2026, 3, 10),
        )
        report_text = "\n".join(
            page.extract_text() or ""
            for page in PdfReader(BytesIO(result)).pages
        )

        for private_value in private_values:
            self.assertNotIn(private_value, report_text)

    def test_rejects_unconfirmed_history_and_selected_values_not_in_history(self) -> None:
        with self.assertRaisesRegex(PDFReportError, "confirmed saved bill"):
            generate_pdf_report(
                self.history[-1],
                self.history[:-1]
                + [
                    {
                        **self.history[-1],
                        "verification_status": "unverified",
                    }
                ],
            )

        with self.assertRaisesRegex(PDFReportError, "match a confirmed record"):
            generate_pdf_report(
                _record("2026-03", 999),
                self.history,
            )

    def test_rejects_prediction_or_estimate_that_does_not_match_history(self) -> None:
        wrong_prediction = {
            **self.prediction,
            "predicted_consumption_kwh": 999,
        }
        with self.assertRaisesRegex(PDFReportError, "does not match"):
            generate_pdf_report(
                self.history[-1],
                self.history,
                prediction=wrong_prediction,
            )

        wrong_estimate = {
            **self.future_estimate,
            "total_payable": self.future_estimate["total_payable"] + 100,
        }
        with self.assertRaisesRegex(PDFReportError, "does not match"):
            generate_pdf_report(
                self.history[-1],
                self.history,
                prediction=self.prediction,
                future_estimate=wrong_estimate,
                future_estimate_optional_inputs=self.optional_inputs,
            )

    def test_missing_periods_are_reported_without_filling_values(self) -> None:
        sparse_history = [
            _record("2026-01", 100),
            _record("2026-03", 130),
        ]
        result = generate_pdf_report(
            sparse_history[-1],
            sparse_history,
            report_date=date(2026, 4, 1),
        )
        report_text = "\n".join(
            page.extract_text() or ""
            for page in PdfReader(BytesIO(result)).pages
        )

        self.assertIn("2026-02", report_text)
        self.assertIn("no consecutive prior period", report_text)
        self.assertIn("No prediction is available", report_text)


if __name__ == "__main__":
    unittest.main()
