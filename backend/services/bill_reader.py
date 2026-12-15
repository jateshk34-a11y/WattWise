"""Local PDF and image extraction for user-provided electricity bills."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from io import BytesIO
import math
import os
from pathlib import Path
import re
import shutil
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
import pytesseract
from pytesseract import Output
from pytesseract.pytesseract import TesseractError, TesseractNotFoundError


MAX_FILE_SIZE_MB = 10
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
MAX_PDF_PAGES = 20
SUPPORTED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}

_NUMBER_PATTERN = re.compile(
    r"(?P<number>\(?\s*-?\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*\)?)"
)
_DATE_PATTERN = re.compile(
    r"\b(?:"
    r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
    r"|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)[\s/-]+\d{1,2},?[\s/-]+\d{4}"
    r"|\d{1,2}[\s/-]+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|"
    r"May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|"
    r"Nov(?:ember)?|Dec(?:ember)?)[\s/-]+\d{4}"
    r")\b",
    re.IGNORECASE,
)
_MONTH_PATTERN = re.compile(
    r"\b(?:"
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\s*(?:[-/]\s*)?\d{2,4}"
    r"|\d{4}[-/]\d{1,2}"
    r")\b",
    re.IGNORECASE,
)


class BillReaderError(ValueError):
    """Raised when an uploaded bill cannot safely be processed."""


_FIELD_SPECS: dict[str, tuple[str, str]] = {
    "provider": (
        r"electricity\s+provider|utility\s+provider|provider\s+name|electricity\s+company|"
        r"distribution\s+company|power\s+company|utility\s+company|electric\s+supplier|provider",
        "text",
    ),
    "billing_month": (
        r"billing\s+month|bill\s+month|billing\s+period|bill\s+period|month",
        "month",
    ),
    "consumer_number": (r"consumer\s+(?:no\.?|number|#)|consumer\s+id", "text"),
    "reference_number": (r"reference\s+(?:no\.?|number|#)|ref\.?\s*(?:no\.?|number|#)", "text"),
    "account_number": (r"account\s+(?:no\.?|number|#)|account\s+id", "text"),
    "contract_number": (r"contract\s+(?:no\.?|number|#)|contract\s+id", "text"),
    "invoice_number": (r"invoice\s+(?:no\.?|number|#)|bill\s+(?:no\.?|number|#)", "text"),
    "customer_number": (r"customer\s+(?:no\.?|number|#)", "text"),
    "customer_id": (r"customer\s+(?:id|identifier|code)", "text"),
    "meter_number": (r"meter\s+(?:no\.?|number|#)|meter\s+id", "text"),
    "issue_date": (r"issue\s+date|date\s+of\s+issue", "date"),
    "reading_date": (r"reading\s+date|meter\s+reading\s+date", "date"),
    "due_date": (r"due\s+date|payment\s+due", "date"),
    "previous_billing_date": (r"previous\s+billing\s+date|prior\s+reading\s+date", "date"),
    "current_billing_date": (r"current\s+billing\s+date|present\s+reading\s+date", "date"),
    "consumption_period": (r"consumption\s+period|billing\s+days|period\s+of\s+consumption", "text"),
    "units_consumed_kwh": (
        r"units\s+consumed|consumed\s+units|units\s+billed|billable\s+units|"
        r"current\s+month\s+units|current\s+units|billed\s+kwh|"
        r"consumption\s+units|total\s+units\s+consumed|kwh\s+consumed|units\s+charged|"
        r"units\s+used|energy\s+consumption|consumption\s+kwh|kwh\s+used|units\s+consumption",
        "number",
    ),
    "previous_meter_reading": (
        r"previous\s+meter\s+reading|prev(?:ious)?\s+reading|opening\s+reading",
        "number",
    ),
    "current_meter_reading": (
        r"current\s+meter\s+reading|current\s+reading|closing\s+reading|"
        r"present\s+reading",
        "number",
    ),
    "electricity_charges": (
        r"electricity\s+charges|energy\s+charges|electricity\s+cost|"
        r"energy\s+cost|current\s+energy\s+charges|current\s+month\s+charges|"
        r"cost\s+of\s+electricity|variable\s+charges|current\s+charges|energy\s+charge",
        "number",
    ),
    "previous_balance": (r"previous\s+balance|opening\s+balance|balance\s+brought\s+forward", "number"),
    "discounts": (r"discounts?|rebates?", "number"),
    "subsidies": (r"subsid(?:y|ies)|government\s+relief", "number"),
    "additional_surcharge": (r"additional\s+surcharge", "number"),
    "surcharge_phl": (r"surcharge\s*\(?\s*phl\s*\)?", "number"),
    "electricity_duty": (r"electricity\s+duty", "number"),
    "sales_tax": (r"sales\s+tax|gst", "number"),
    "taxes_and_duties": (r"taxes\s+and\s+duties", "number"),
    "outstanding_balance": (r"outstanding\s+balance|previous\s+dues?", "number"),
    "amount_due": (r"amount\s+due", "number"),
    "amount_payable_before_due_date": (
        r"amount\s+payable\s+(?:within|before)\s+due\s+date", "number"
    ),
    "amount_payable_after_due_date": (
        r"amount\s+payable\s+after\s+due\s+date|amount\s+after\s+due\s+date|payable\s+after\s+due", "number"
    ),
    "late_payment_surcharge": (r"late\s+payment\s+surcharge|\d{1,2}%\s*lps", "number"),
    "fixed_charges": (r"fixed\s+charges?|service\s+charges?", "number"),
    "taxes": (r"taxes|tax\s+amount|general\s+sales\s+tax", "number"),
    "adjustments": (r"adjustments?|rebate|credit", "number"),
    "total_payable": (
        r"total\s+payable|amount\s+payable(?!\s+(?:after|within|before)\s+due\s+date)|net\s+payable|total\s+bill|"
        r"bill\s+amount|payable\s+amount|grand\s+total",
        "number",
    ),
}

_KNOWN_PROVIDERS = {
    "K-Electric": r"\bK[\s-]?Electric\b|\bKE\s+Electricity\b",
    "LESCO": r"\bLESCO\b|Lahore\s+Electric\s+Supply\s+Company",
    "MEPCO": r"\bMEPCO\b|Multan\s+Electric\s+Power\s+Company",
    "FESCO": r"\bFESCO\b|Faisalabad\s+Electric\s+Supply\s+Company",
    "IESCO": r"\bIESCO\b|Islamabad\s+Electric\s+Supply\s+Company",
    "GEPCO": r"\bGEPCO\b|Gujranwala\s+Electric\s+Power\s+Company",
    "HESCO": r"\bHESCO\b|Hyderabad\s+Electric\s+Supply\s+Company",
    "SEPCO": r"\bSEPCO\b|Sukkur\s+Electric\s+Power\s+Company",
    "PESCO": r"\bPESCO\b|Peshawar\s+Electric\s+Supply\s+Company",
    "QESCO": r"\bQESCO\b|Quetta\s+Electric\s+Supply\s+Company",
}


def validate_bill_file(
    file_name: str,
    file_bytes: bytes,
    *,
    max_file_size_bytes: int = MAX_FILE_SIZE_BYTES,
) -> str:
    """Validate extension, size, and file signature; return the file type."""
    if not isinstance(file_name, str) or not file_name.strip():
        raise BillReaderError("The uploaded file must have a name.")
    if not isinstance(file_bytes, bytes):
        raise TypeError("File content must be supplied as bytes.")
    if max_file_size_bytes <= 0:
        raise ValueError("The maximum file size must be a positive number.")
    if not file_bytes:
        raise BillReaderError("The uploaded file is empty.")
    if len(file_bytes) > max_file_size_bytes:
        limit_mb = max_file_size_bytes / (1024 * 1024)
        raise BillReaderError(f"The file exceeds the {limit_mb:g} MB upload limit.")

    extension = Path(file_name).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise BillReaderError("Unsupported file type. Upload a PDF, JPG, JPEG, or PNG.")

    if extension == ".pdf":
        if b"%PDF-" not in file_bytes[:1024]:
            raise BillReaderError("The file extension is PDF, but its content is not a PDF.")
        return "pdf"

    if b"%PDF-" in file_bytes[:1024]:
        raise BillReaderError("The file extension does not match its PDF content.")

    expected_format = "JPEG" if extension in {".jpg", ".jpeg"} else "PNG"
    try:
        with Image.open(BytesIO(file_bytes)) as image:
            if image.format != expected_format:
                raise BillReaderError(
                    f"The file extension does not match its {image.format or 'unknown'} image content."
                )
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise BillReaderError(
                    f"The image exceeds the {MAX_IMAGE_PIXELS:,}-pixel processing limit."
                )
            image.verify()
    except BillReaderError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise BillReaderError("The image is unreadable or damaged.") from error
    return "image"


def _find_tesseract() -> str:
    configured = os.environ.get("TESSERACT_CMD", "").strip().strip('"')
    if configured and Path(configured).is_file():
        return configured
    executable = shutil.which("tesseract")
    if executable:
        return executable

    candidates = [
        Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "Tesseract-OCR" / "tesseract.exe")
        candidates.append(Path(local_app_data) / "Tesseract-OCR" / "tesseract.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise BillReaderError(
        "Tesseract OCR was not found. Install Tesseract and ensure it is available "
        "on PATH or in its standard Windows installation folder."
    )


def _prepare_image(image: Image.Image) -> Image.Image:
    image = ImageOps.exif_transpose(image)
    if image.width * image.height > MAX_IMAGE_PIXELS:
        raise BillReaderError(
            f"The image exceeds the {MAX_IMAGE_PIXELS:,}-pixel processing limit."
        )

    processed = ImageOps.autocontrast(ImageOps.grayscale(image))
    if processed.width < 1200:
        scale = min(2, 1200 / processed.width)
        processed = processed.resize(
            (round(processed.width * scale), round(processed.height * scale)),
            Image.Resampling.LANCZOS,
        )
    return processed


def _ocr_image(image: Image.Image) -> list[tuple[str, float]]:
    """Return recognized lines and their average Tesseract word confidence."""
    pytesseract.pytesseract.tesseract_cmd = _find_tesseract()
    processed = _prepare_image(image)
    try:
        result = pytesseract.image_to_data(
            processed,
            output_type=Output.DICT,
            config="--psm 6",
        )
    except TesseractNotFoundError as error:
        raise BillReaderError(
            "Tesseract OCR could not be started. Check the Tesseract installation."
        ) from error
    except (TesseractError, OSError) as error:
        raise BillReaderError("Tesseract could not read this image.") from error

    grouped_words: dict[tuple[str, str, str], list[tuple[str, float]]] = defaultdict(list)
    for index, word in enumerate(result["text"]):
        text = str(word).strip()
        if not text:
            continue
        try:
            confidence = float(result["conf"][index])
        except (TypeError, ValueError):
            confidence = -1.0
        key = (
            str(result["block_num"][index]),
            str(result["par_num"][index]),
            str(result["line_num"][index]),
        )
        grouped_words[key].append((text, confidence))

    lines: list[tuple[str, float]] = []
    for words in grouped_words.values():
        text = " ".join(word for word, _ in words)
        valid_confidences = [score for _, score in words if score >= 0]
        confidence = (
            sum(valid_confidences) / len(valid_confidences)
            if valid_confidences
            else 0.0
        )
        lines.append((text, confidence))
    return lines


def _render_pdf_page(pdf_document: Any, page_number: int) -> Image.Image:
    page = pdf_document[page_number]
    bitmap = None
    try:
        width, height = page.get_size()
        if width * height * 4 > MAX_IMAGE_PIXELS:
            raise BillReaderError(
                f"PDF page {page_number + 1} exceeds the image processing limit."
            )
        bitmap = page.render(scale=2)
        return bitmap.to_pil()
    finally:
        if bitmap is not None:
            bitmap.close()
        page.close()


def _has_embedded_text(text: str) -> bool:
    return sum(character.isalnum() for character in text) >= 20


def _extract_pdf_lines(
    file_bytes: bytes,
) -> tuple[list[tuple[str, float]], int, int]:
    try:
        reader = PdfReader(BytesIO(file_bytes), strict=False)
        if reader.is_encrypted:
            raise BillReaderError(
                "This PDF is password-protected. Upload an unlocked copy."
            )
        page_count = len(reader.pages)
        if page_count > MAX_PDF_PAGES:
            raise BillReaderError(
                f"The PDF has {page_count} pages; the limit is {MAX_PDF_PAGES}."
            )
        page_texts = [page.extract_text() or "" for page in reader.pages]
    except BillReaderError:
        raise
    except Exception as error:
        raise BillReaderError("The PDF is unreadable or damaged.") from error

    scanned_pages = [
        page_number
        for page_number, text in enumerate(page_texts)
        if not _has_embedded_text(text)
    ]
    pdf_document = None
    if scanned_pages:
        try:
            import pypdfium2

            pdf_document = pypdfium2.PdfDocument(file_bytes)
        except Exception as error:
            raise BillReaderError(
                "This PDF needs OCR, but its pages could not be rendered. "
                "Check the PDF file and PDFium installation."
            ) from error

    lines: list[tuple[str, float]] = []
    ocr_page_count = 0
    try:
        for page_number, text in enumerate(page_texts):
            if page_number in scanned_pages:
                try:
                    image = _render_pdf_page(pdf_document, page_number)
                    lines.extend(_ocr_image(image))
                    ocr_page_count += 1
                except BillReaderError:
                    raise
                except Exception as error:
                    raise BillReaderError(
                        f"PDF page {page_number + 1} could not be rendered or read."
                    ) from error
            else:
                lines.extend((line, 100.0) for line in text.splitlines() if line.strip())
    finally:
        if pdf_document is not None:
            pdf_document.close()

    text_page_count = page_count - ocr_page_count
    return lines, text_page_count, ocr_page_count


def _parse_number(value: str) -> float | None:
    match = _NUMBER_PATTERN.search(value)
    if not match:
        return None
    number_text = match.group("number").strip().replace(",", "").replace(" ", "")
    if number_text.startswith("(") and number_text.endswith(")"):
        number_text = f"-{number_text[1:-1]}"
    try:
        number = Decimal(number_text)
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    result = float(number)
    return result if math.isfinite(result) else None


def _line_field_value(line: str, kind: str) -> str | float | None:
    if kind == "text":
        return line.strip(" \t:=-")
    if kind == "date":
        match = _DATE_PATTERN.search(line)
        return match.group(0).strip() if match else None
    if kind == "month":
        month_text = re.split(
            r"\b(?:issue|due|payment|reading)\s*(?:date)?\b",
            line,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        match = _MONTH_PATTERN.search(month_text)
        if match:
            value = match.group(0).strip()
            compact = re.fullmatch(
                r"(?P<month>[A-Za-z]+)\s*[-/]\s*(?P<year>\d{2,4})", value
            )
            if compact:
                year = compact.group("year")
                year = f"20{year}" if len(year) == 2 else year
                value = f"{compact.group('month')} {year}"
            return value
        # Do not put an entire OCR line (often including an issue date and
        # account details) into the billing-month field when no month was read.
        return None
    return _parse_number(line)


def _extract_fields(
    lines: list[tuple[str, float]],
) -> dict[str, dict[str, str | float | None]]:
    fields: dict[str, dict[str, str | float | None]] = {
        key: {
            "value": None,
            "confidence": 0.0,
            "confidence_status": "not_found",
            "verification_status": "not_found",
            "source_line": None,
        }
        for key in _FIELD_SPECS
    }

    for line, ocr_confidence in lines:
        stripped_line = line.strip()
        if not stripped_line:
            continue

        if fields["provider"]["value"] is None:
            for provider_name, provider_pattern in _KNOWN_PROVIDERS.items():
                if re.search(provider_pattern, stripped_line, re.IGNORECASE):
                    _set_field(fields, "provider", provider_name, stripped_line, ocr_confidence)
                    break

        for field_name, (label_pattern, kind) in _FIELD_SPECS.items():
            label_match = re.search(
                rf"(?:{label_pattern})\b\s*(?::|=|-)?\s*(.*)$",
                stripped_line,
                re.IGNORECASE,
            )
            if not label_match:
                continue
            value = _line_field_value(label_match.group(1), kind)
            if value is None or fields[field_name]["value"] is not None:
                continue
            _set_field(fields, field_name, value, stripped_line, ocr_confidence)

    return fields


def _set_field(
    fields: dict[str, dict[str, str | float | None]],
    field_name: str,
    value: str | float,
    source_line: str,
    ocr_confidence: float,
) -> None:
    confidence = round(min(max(ocr_confidence / 100 * 0.98, 0.0), 0.98), 2)
    if confidence >= 0.85:
        confidence_status = "high"
    elif confidence >= 0.65:
        confidence_status = "medium"
    else:
        confidence_status = "low"
    fields[field_name] = {
        "value": value,
        "confidence": confidence,
        "confidence_status": confidence_status,
        "verification_status": "unverified",
        "source_line": source_line,
    }


def extract_bill_data(file_name: str, file_bytes: bytes) -> dict[str, object]:
    """Extract bill text and labelled fields from a PDF or image.

    The returned field values are suggestions only. All found values begin
    unverified and carry a confidence score; missing values remain ``None``.
    """
    file_type = validate_bill_file(file_name, file_bytes)
    if file_type == "image":
        try:
            with Image.open(BytesIO(file_bytes)) as image:
                lines = _ocr_image(image)
        except BillReaderError:
            raise
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise BillReaderError("The image is unreadable or damaged.") from error
        text_page_count = 0
        ocr_page_count = 1
    else:
        lines, text_page_count, ocr_page_count = _extract_pdf_lines(file_bytes)

    extracted_text = "\n".join(line for line, _ in lines).strip()
    fields = _extract_fields(lines)
    missing_fields = [
        field_name for field_name, field in fields.items() if field["value"] is None
    ]
    warnings: list[str] = []
    if not extracted_text:
        warnings.append("No readable text was found in this document.")
    if missing_fields:
        warnings.append(
            "Some bill fields were not found. Review the document and fill them in if known."
        )
    uncertain_fields = [
        field_name
        for field_name, field in fields.items()
        if field["confidence_status"] in {"low", "medium"}
    ]
    if uncertain_fields:
        warnings.append(
            "Low- or medium-confidence fields need careful review: "
            + ", ".join(uncertain_fields)
            + "."
        )

    extraction_method = (
        "mixed"
        if text_page_count and ocr_page_count
        else "pdf_text"
        if text_page_count
        else "tesseract"
        if ocr_page_count
        else "none"
    )
    return {
        "file_name": Path(file_name).name,
        "file_type": file_type,
        "extraction_method": extraction_method,
        "extracted_text": extracted_text,
        "fields": fields,
        "missing_fields": missing_fields,
        "warnings": warnings,
        "pages_processed": text_page_count + ocr_page_count,
        "ocr_pages": ocr_page_count,
        "text_pages": text_page_count,
    }


def parse_confirmed_value(field_name: str, value: object) -> str | float | None:
    """Validate a user-edited value before it is marked as confirmed."""
    if field_name not in _FIELD_SPECS:
        raise ValueError(f"Unknown bill field: {field_name}.")
    if value is None or (isinstance(value, str) and not value.strip()):
        return None

    _, kind = _FIELD_SPECS[field_name]
    if kind != "number":
        if not isinstance(value, str):
            raise TypeError(f"{field_name} must be entered as text.")
        return value.strip()

    if isinstance(value, bool):
        raise TypeError(f"{field_name} must be a number.")
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{field_name} must be a finite number.")
    elif isinstance(value, str):
        number = _parse_number(value)
        if number is None or not re.fullmatch(
            r"\s*(?:Rs\.?\s*|PKR\s*)?\(?\s*-?\s*"
            r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*\)?\s*",
            value,
            re.IGNORECASE,
        ):
            raise ValueError(f"{field_name} must contain one valid number.")
    else:
        raise TypeError(f"{field_name} must be a number.")

    if number < 0 and field_name != "adjustments":
        raise ValueError(f"{field_name} cannot be negative.")
    return number
