from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter

from backend.services.bill_reader import (
    BillReaderError,
    _bill_review_issues,
    _extract_fields,
    _normalize_extracted_fields,
    extract_bill_data,
    parse_confirmed_value,
    validate_bill_file,
)


def _synthetic_bill_image() -> Image.Image:
    """Create a fictional bill page for OCR tests; it is not real customer data."""
    image = Image.new("RGB", (1800, 1000), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default(size=34)

    sample_lines = [
        "K-ELECTRIC",
        "Billing Month: January 2025",
        "Due Date: 15/02/2025",
        "Units Consumed: 250 kWh",
        "Previous Meter Reading: 1000",
        "Current Meter Reading: 1250",
        "Electricity Charges: Rs. 5000.00",
        "Fixed Charges: Rs. 200.00",
        "Taxes: Rs. 750.00",
        "Adjustments: -50.00",
        "Total Payable: Rs. 5900.00",
    ]
    for line_number, line in enumerate(sample_lines):
        draw.text((60, 35 + line_number * 78), line, fill="black", font=font)
    return image


def _image_bytes(image: Image.Image, image_format: str = "PNG") -> bytes:
    buffer = BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


def _synthetic_text_pdf(lines: list[str]) -> bytes:
    """Build a minimal text-only PDF for embedded-text extraction tests."""
    content_lines = ["BT /F1 14 Tf 50 750 Td"]
    for index, line in enumerate(lines):
        escaped = line.replace("\\", "\\\\").replace("(", r"\(").replace(")", r"\)")
        if index:
            content_lines.append("0 -22 Td")
        content_lines.append(f"({escaped}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode("ascii")
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(pdf)


def _blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class BillReaderTests(unittest.TestCase):
    def test_image_ocr_extracts_synthetic_bill_fields(self) -> None:
        result = extract_bill_data(
            "synthetic-bill.png",
            _image_bytes(_synthetic_bill_image()),
        )

        self.assertEqual(result["extraction_method"], "tesseract")
        self.assertIn("Units Consumed", result["extracted_text"])
        fields = result["fields"]
        self.assertEqual(fields["provider"]["value"], "K-Electric")
        self.assertEqual(fields["billing_month"]["value"], "January 2025")
        self.assertEqual(fields["due_date"]["value"], "15/02/2025")
        self.assertEqual(fields["units_consumed_kwh"]["value"], 250.0)
        self.assertEqual(fields["previous_meter_reading"]["value"], 1000.0)
        self.assertEqual(fields["current_meter_reading"]["value"], 1250.0)
        self.assertEqual(fields["electricity_charges"]["value"], 5000.0)
        self.assertEqual(fields["fixed_charges"]["value"], 200.0)
        self.assertEqual(fields["taxes"]["value"], 750.0)
        self.assertEqual(fields["adjustments"]["value"], -50.0)
        self.assertEqual(fields["total_payable"]["value"], 5900.0)
        self.assertEqual(fields["total_payable"]["verification_status"], "unverified")
        self.assertGreaterEqual(fields["total_payable"]["confidence"], 0.0)
        self.assertLessEqual(fields["total_payable"]["confidence"], 1.0)
        self.assertIn(
            fields["total_payable"]["confidence_status"],
            {"high", "medium", "low"},
        )

    def test_pdf_embedded_text_is_extracted_without_ocr(self) -> None:
        pdf = _synthetic_text_pdf(
            [
                "Provider: Example Power",
                "Units Consumed: 120 kWh",
                "Total Payable: Rs. 2400.00",
            ]
        )
        result = extract_bill_data("synthetic-text-bill.pdf", pdf)

        self.assertEqual(result["extraction_method"], "pdf_text")
        self.assertEqual(result["text_pages"], 1)
        self.assertEqual(result["ocr_pages"], 0)
        self.assertEqual(result["fields"]["provider"]["value"], "Example Power")
        self.assertEqual(result["fields"]["units_consumed_kwh"]["value"], 120.0)
        self.assertEqual(result["fields"]["total_payable"]["value"], 2400.0)

    def test_zero_positive_and_missing_consumption_remain_distinct(self) -> None:
        common_lines = [
            "Provider: Example Power",
            "Billing Period: 2026-01",
            "Account Number: EX-12345",
            "Total Payable: 0.00",
        ]
        zero_result = extract_bill_data(
            "zero-units.pdf",
            _synthetic_text_pdf([*common_lines, "Units Consumed: 0 kWh"]),
        )
        positive_result = extract_bill_data(
            "positive-units.pdf",
            _synthetic_text_pdf([*common_lines, "Units Consumed: 12.5 kWh"]),
        )
        missing_result = extract_bill_data(
            "missing-units.pdf",
            _synthetic_text_pdf(common_lines),
        )

        self.assertEqual(zero_result["fields"]["units_consumed_kwh"]["value"], 0.0)
        self.assertNotIn("units_consumed_kwh", zero_result["missing_fields"])
        self.assertEqual(positive_result["fields"]["units_consumed_kwh"]["value"], 12.5)
        self.assertIsNone(missing_result["fields"]["units_consumed_kwh"]["value"])
        self.assertIn("units_consumed_kwh", missing_result["missing_fields"])

    def test_scanned_pdf_page_is_rendered_and_ocr_processed(self) -> None:
        image = _synthetic_bill_image()
        buffer = BytesIO()
        image.save(buffer, format="PDF", resolution=150.0)

        result = extract_bill_data("synthetic-scanned-bill.pdf", buffer.getvalue())

        self.assertEqual(result["extraction_method"], "tesseract")
        self.assertEqual(result["ocr_pages"], 1)
        self.assertEqual(result["fields"]["units_consumed_kwh"]["value"], 250.0)
        self.assertEqual(result["fields"]["total_payable"]["value"], 5900.0)

    def test_jpg_and_jpeg_images_run_through_local_ocr(self) -> None:
        image = _synthetic_bill_image()
        for extension in ("jpg", "jpeg"):
            with self.subTest(extension=extension):
                result = extract_bill_data(f"synthetic.{extension}", _image_bytes(image, "JPEG"))
                self.assertEqual(result["file_type"], "image")
                self.assertEqual(result["extraction_method"], "tesseract")
                self.assertEqual(result["fields"]["units_consumed_kwh"]["value"], 250.0)

    def test_invalid_file_types_and_mismatched_signatures_are_rejected(self) -> None:
        with self.assertRaisesRegex(BillReaderError, "Unsupported file type"):
            validate_bill_file("bill.txt", b"not a bill")
        with self.assertRaisesRegex(BillReaderError, "does not match"):
            validate_bill_file("bill.png", b"%PDF-1.4\nnot an image")

    def test_file_size_limit_is_enforced(self) -> None:
        with self.assertRaisesRegex(BillReaderError, "upload limit"):
            validate_bill_file("bill.pdf", b"%PDF-1.4\ncontent", max_file_size_bytes=5)

    def test_damaged_and_unreadable_documents_are_rejected(self) -> None:
        with self.assertRaisesRegex(BillReaderError, "not a PDF"):
            extract_bill_data("bill.pdf", b"not a PDF")
        with self.assertRaisesRegex(BillReaderError, "unreadable or damaged"):
            extract_bill_data("damaged.pdf", b"%PDF-1.4\nnot a valid PDF")
        with self.assertRaisesRegex(BillReaderError, "unreadable or damaged"):
            extract_bill_data("damaged.jpg", b"\xff\xd8not a complete image")

    def test_missing_fields_remain_empty_for_unreadable_image_text(self) -> None:
        blank_image = Image.new("RGB", (1200, 700), "white")
        result = extract_bill_data("blank.png", _image_bytes(blank_image))

        self.assertEqual(result["extracted_text"], "")
        self.assertTrue(result["warnings"])
        self.assertTrue(result["missing_fields"])
        self.assertTrue(
            all(item["value"] is None for item in result["fields"].values())
        )
        self.assertTrue(
            all(
                item["verification_status"] == "not_found"
                for item in result["fields"].values()
            )
        )

    def test_low_confidence_ocr_value_is_marked_for_review(self) -> None:
        image_data = _image_bytes(_synthetic_bill_image())
        with patch(
            "backend.services.bill_reader._ocr_image",
            return_value=[("Units Consumed: 250 kWh", 35.0)],
        ):
            result = extract_bill_data("uncertain.png", image_data)

        field = result["fields"]["units_consumed_kwh"]
        self.assertEqual(field["value"], 250.0)
        self.assertLess(field["confidence"], 0.65)
        self.assertEqual(field["confidence_status"], "low")
        self.assertEqual(field["verification_status"], "unverified")

    def test_optional_fields_and_their_confidence_do_not_create_warnings(self) -> None:
        image_data = _image_bytes(_synthetic_bill_image())
        recognized = [
            ("Billing Month: January 2025", 95.0),
            ("Reference No: REF-12345", 95.0),
            ("Units Consumed: 250 kWh", 95.0),
            ("Amount Due: 1250.00", 95.0),
            ("Provider: Example Power", 30.0),
            ("Amount Payable after Due Date: 1400.00", 30.0),
        ]
        with patch("backend.services.bill_reader._ocr_image", return_value=recognized):
            result = extract_bill_data("optional-fields.png", image_data)

        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["missing_fields"], [])
        self.assertIsNone(result["fields"]["sales_tax"]["value"])
        self.assertEqual(result["fields"]["amount_due"]["value"], 1250.0)
        self.assertEqual(
            result["fields"]["amount_payable_after_due_date"]["value"], 1400.0
        )

    def test_only_missing_or_uncertain_important_fields_are_reported(self) -> None:
        image_data = _image_bytes(_synthetic_bill_image())
        recognized = [
            ("Billing Month: January 2025", 95.0),
            ("Account No: ACCT-12345", 95.0),
            ("Units Consumed: 250 kWh", 35.0),
            ("Total Payable: 1250.00", 95.0),
            ("Sales Tax: 50.00", 30.0),
        ]
        with patch("backend.services.bill_reader._ocr_image", return_value=recognized):
            result = extract_bill_data("uncertain-important.png", image_data)

        self.assertEqual(result["missing_fields"], [])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("units consumed", result["warnings"][0])
        self.assertNotIn("sales_tax", result["warnings"][0])

    def test_compact_kelectric_month_dates_meter_values_and_identifiers_are_separate(self) -> None:
        image_data = _image_bytes(_synthetic_bill_image())
        recognized = [
            ("Billing Month: Jul-25 Issue Date: 28-Jul-2025", 92.0),
            ("Reading Date: 24-Jul-2025", 90.0),
            ("Due Date: 11-Aug-2025", 90.0),
            ("Previous Meter Reading: 20521", 92.0),
            ("Current Meter Reading: 20693", 91.0),
            ("Units Consumed: 172 kWh", 94.0),
            ("Consumer Number: QA-123456", 90.0),
            ("Account Number: QA-654321", 90.0),
            ("Contract Number: CONTRACT-123", 90.0),
        ]
        with patch("backend.services.bill_reader._ocr_image", return_value=recognized):
            fields = extract_bill_data("synthetic-ke-bill.png", image_data)["fields"]
        self.assertEqual(fields["billing_month"]["value"], "Jul 2025")
        self.assertEqual(fields["issue_date"]["value"], "28-Jul-2025")
        self.assertEqual(fields["reading_date"]["value"], "24-Jul-2025")
        self.assertEqual(fields["due_date"]["value"], "11-Aug-2025")
        self.assertEqual(fields["previous_meter_reading"]["value"], 20521.0)
        self.assertEqual(fields["current_meter_reading"]["value"], 20693.0)
        self.assertEqual(fields["units_consumed_kwh"]["value"], 172.0)
        self.assertEqual(fields["consumer_number"]["value"], "QA-123456")
        self.assertEqual(fields["account_number"]["value"], "QA-654321")
        self.assertEqual(fields["contract_number"]["value"], "CONTRACT-123")

    def test_date_is_not_inferred_as_billing_month_and_slab_values_are_not_total_units(self) -> None:
        image_data = _image_bytes(_synthetic_bill_image())
        with patch(
            "backend.services.bill_reader._ocr_image",
            return_value=[
                ("Issue Date: 28-Jul-2025", 90.0),
                ("Due Date: 11-Aug-2025", 90.0),
                ("Billing slab units: 34.40", 90.0),
                ("34.40 65.60 72", 90.0),
            ],
        ):
            fields = extract_bill_data("ambiguous-bill.png", image_data)["fields"]
        self.assertIsNone(fields["billing_month"]["value"])
        self.assertIsNone(fields["units_consumed_kwh"]["value"])

    def test_adjacent_month_token_is_corrected_only_when_a_full_date_confirms_it(self) -> None:
        fields = _extract_fields([
            ("28:Mar-2025 Mat-25", 80.0),
        ])

        self.assertEqual(fields["billing_month"]["value"], "Mar 2025")
        self.assertIsNone(
            _extract_fields([("Issue Date: 28-Mar-2025", 95.0)])[
                "billing_month"
            ]["value"]
        )

    def test_supplied_bill_images_extract_visible_critical_fields(self) -> None:
        sample_dir = Path(__file__).resolve().parents[1] / "test-bills"

        bill1 = (sample_dir / "bill1.png").read_bytes()
        bill1_fields = extract_bill_data("bill1.png", bill1)["fields"]
        self.assertEqual(bill1_fields["provider"]["value"], "K-Electric")
        self.assertEqual(bill1_fields["billing_month"]["value"], "Mar 2025")
        self.assertRegex(str(bill1_fields["account_number"]["value"]), r"^\d{9,16}$")
        self.assertEqual(bill1_fields["units_consumed_kwh"]["value"], 125.0)
        self.assertEqual(bill1_fields["total_payable"]["value"], 13900.0)

        bill2 = (sample_dir / "bill2.png").read_bytes()
        bill2_fields = extract_bill_data("bill2.png", bill2)["fields"]
        self.assertEqual(bill2_fields["units_consumed_kwh"]["value"], 172.0)
        self.assertEqual(bill2_fields["amount_due"]["value"], 2071.0)
        self.assertIsNone(bill2_fields["total_payable"]["value"])

    def test_k_electric_surcharge_tax_and_amount_due_labels_stay_individual(self) -> None:
        image_data = _image_bytes(_synthetic_bill_image())
        recognized = [
            ("Energy Charges: 1000", 90.0),
            ("Additional Surcharge: 20", 90.0),
            ("Surcharge (PHL): 30", 90.0),
            ("Electricity Duty: 40", 90.0),
            ("Sales Tax: 50", 90.0),
            ("Outstanding Balance: 300", 90.0),
            ("Amount Due: 1200", 90.0),
            ("Amount Payable within Due Date: 1200", 90.0),
            ("Amount Payable after Due Date: 1260", 90.0),
            ("5% LPS: 60", 90.0),
        ]
        with patch("backend.services.bill_reader._ocr_image", return_value=recognized):
            fields = extract_bill_data("synthetic-charges.png", image_data)["fields"]
        self.assertEqual(fields["electricity_charges"]["value"], 1000.0)
        self.assertEqual(fields["additional_surcharge"]["value"], 20.0)
        self.assertEqual(fields["surcharge_phl"]["value"], 30.0)
        self.assertEqual(fields["electricity_duty"]["value"], 40.0)
        self.assertEqual(fields["sales_tax"]["value"], 50.0)
        self.assertEqual(fields["outstanding_balance"]["value"], 300.0)
        self.assertEqual(fields["amount_due"]["value"], 1200.0)
        self.assertEqual(fields["amount_payable_before_due_date"]["value"], 1200.0)
        self.assertEqual(fields["amount_payable_after_due_date"]["value"], 1260.0)
        self.assertEqual(fields["late_payment_surcharge"]["value"], 60.0)
        self.assertIsNone(fields["total_payable"]["value"])

    def test_provider_independent_labels_and_known_provider_detection(self) -> None:
        lines = []
        for provider in ("LESCO", "MEPCO", "FESCO", "IESCO", "GEPCO", "HESCO", "SEPCO", "PESCO", "QESCO"):
            lines = [(provider, 96.0)]
            fields = _extract_fields(lines)
            self.assertEqual(fields["provider"]["value"], provider)
        fields = _extract_fields([
            ("Provider Name: North Valley Power", 96.0),
            ("Reference No: REF-009812", 96.0),
            ("Customer ID: CUST-7721", 96.0),
            ("Meter No: MTR-5561", 96.0),
            ("Billing Period: 2026-03", 96.0),
            ("Previous Billing Date: 10-Feb-2026", 96.0),
            ("Current Billing Date: 10-Mar-2026", 96.0),
            ("Consumption Period: 28 days", 96.0),
            ("Units Used: 321 kWh", 96.0),
            ("Current Charges: PKR 4,210.50", 96.0),
            ("Previous Balance: 500.00", 96.0),
            ("Discount: 25.00", 96.0),
            ("Subsidy: 100.00", 96.0),
            ("Amount After Due Date: 5,000.00", 96.0),
        ])
        expected = {
            "provider": "North Valley Power", "reference_number": "REF-009812",
            "customer_id": "CUST-7721", "meter_number": "MTR-5561",
            "billing_month": "2026-03", "previous_billing_date": "10-Feb-2026",
            "current_billing_date": "10-Mar-2026", "consumption_period": "28 days",
            "units_consumed_kwh": 321.0, "electricity_charges": 4210.5,
            "previous_balance": 500.0, "discounts": 25.0, "subsidies": 100.0,
            "amount_payable_after_due_date": 5000.0,
        }
        for key, value in expected.items():
            self.assertEqual(fields[key]["value"], value, key)
        self.assertTrue(all(item["verification_status"] == "unverified" for item in fields.values() if item["value"] is not None))

    def test_multiple_provider_layouts_extract_distinct_identifiers_and_units(self) -> None:
        documents = {
            "LESCO-reference": [
                "Provider: LESCO",
                "Billing Period: 03/2026",
                "Reference No: 001234567890",
                "Previous Reading: 1800",
                "Current Reading: 2145",
                "Current Month Units: 345 kWh",
                "Net Payable: 4200.00",
            ],
            "MEPCO-account": [
                "Utility Name: MEPCO",
                "Billing Cycle: February 2026",
                "Account ID: 00004215",
                "Consumption (kWh): 287",
                "Electricity Charges: 3100.00",
                "Total Amount Due: 3650.00",
            ],
            "unknown-provider-customer-id": [
                "Power Company: North Valley Power",
                "Statement Period: 2026-01",
                "Customer ID: CUST-009",
                "Energy Consumed: 95 kWh",
                "Total Bill: 800.00",
            ],
        }
        expected = {
            "LESCO-reference": {
                "provider": "LESCO",
                "billing_month": "2026-03",
                "reference_number": "001234567890",
                "previous_meter_reading": 1800.0,
                "current_meter_reading": 2145.0,
                "units_consumed_kwh": 345.0,
                "total_payable": 4200.0,
            },
            "MEPCO-account": {
                "provider": "MEPCO",
                "billing_month": "February 2026",
                "account_number": "00004215",
                "units_consumed_kwh": 287.0,
                "electricity_charges": 3100.0,
                "total_payable": 3650.0,
            },
            "unknown-provider-customer-id": {
                "provider": "North Valley Power",
                "billing_month": "2026-01",
                "customer_id": "CUST-009",
                "units_consumed_kwh": 95.0,
                "total_payable": 800.0,
            },
        }
        for document, lines in documents.items():
            with self.subTest(document=document):
                result = extract_bill_data(
                    f"{document}.pdf",
                    _synthetic_text_pdf(lines),
                )
                fields = result["fields"]
                for field_name, expected_value in expected[document].items():
                    self.assertEqual(fields[field_name]["value"], expected_value, field_name)
                self.assertEqual(result["missing_fields"], [])

    def test_units_do_not_fall_back_to_meter_rate_or_demand_values(self) -> None:
        fields = _extract_fields([
            ("Previous Meter Reading: 1800", 96.0),
            ("Current Meter Reading: 2145", 96.0),
            ("Unit Rate: 0.31", 96.0),
            ("MDI: 4.5", 96.0),
            ("Units MDI: 6.3", 96.0),
            ("Tariff: 1.25", 96.0),
        ])

        self.assertIsNone(fields["units_consumed_kwh"]["value"])
        self.assertEqual(fields["previous_meter_reading"]["value"], 1800.0)
        self.assertEqual(fields["current_meter_reading"]["value"], 2145.0)

    def test_identifier_does_not_absorb_grouped_payable_amounts(self) -> None:
        fields = _extract_fields([
            ("Contract Number 2071 2,187 2,243", 96.0),
        ])

        self.assertEqual(fields["contract_number"]["value"], "2071")

    def test_equivalent_external_field_names_are_normalized_before_validation(self) -> None:
        confirmed = {
            "billing period": {"value":"2026-05", "confidence_status":"high"},
            "ref no": {"value":"0009001", "confidence_status":"high"},
            "consumption": {"value":125.0, "confidence_status":"high"},
            "grand total": {"value":1900.0, "confidence_status":"high"},
        }
        fields = _normalize_extracted_fields(confirmed)

        self.assertEqual(fields["billing_month"]["value"], "2026-05")
        self.assertEqual(fields["reference_number"]["value"], "0009001")
        self.assertEqual(fields["units_consumed_kwh"]["value"], 125.0)
        self.assertEqual(fields["total_payable"]["value"], 1900.0)
        self.assertEqual(_bill_review_issues(fields), ([], []))

    def test_missing_tesseract_has_clear_installation_guidance(self) -> None:
        image_data = _image_bytes(_synthetic_bill_image())
        with patch("backend.services.bill_reader.shutil.which", return_value=None), patch("pathlib.Path.is_file", return_value=False):
            with self.assertRaisesRegex(BillReaderError, "Tesseract OCR was not found.*Install Tesseract"):
                extract_bill_data("scanned.png", image_data)

    def test_confirmed_value_parser_validates_numeric_values(self) -> None:
        self.assertEqual(parse_confirmed_value("units_consumed_kwh", "1,250"), 1250.0)
        self.assertEqual(parse_confirmed_value("adjustments", "-25.50"), -25.5)
        self.assertIsNone(parse_confirmed_value("taxes", ""))
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            parse_confirmed_value("taxes", "-1")
        with self.assertRaisesRegex(ValueError, "one valid number"):
            parse_confirmed_value("units_consumed_kwh", "250 kWh")


if __name__ == "__main__":
    unittest.main()
