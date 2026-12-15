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

from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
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
    r"|\d{1,2}[\s/:.-]+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|"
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
    r"|\d{1,2}[-/]\d{4}"
    r")\b",
    re.IGNORECASE,
)
_MONTH_YEAR_OCR_PATTERN = re.compile(
    r"\b(?P<month>[A-Za-z]{3,9})[-/\s]+(?P<year>\d{2,4})\b",
    re.IGNORECASE,
)


class BillReaderError(ValueError):
    """Raised when an uploaded bill cannot safely be processed."""


_FIELD_SPECS: dict[str, tuple[str, str]] = {
    "provider": (
        r"electricity\s+provider|utility\s+provider|provider\s+name|electricity\s+company|"
        r"distribution\s+company|power\s+company|utility\s+company|electric\s+supplier|"
        r"electricity\s+supplier|company\s+name|utility\s+name|provider",
        "text",
    ),
    "billing_month": (
        r"billing\s+month|bill\s+month|billing\s+period|bill\s+period|billing\s+cycle|"
        r"service\s+period|statement\s+period|month",
        "month",
    ),
    "consumer_number": (r"consumer\s+(?:no\.?|number|#)|consumer\s+(?:id|identifier)", "identifier"),
    "reference_number": (r"reference\s+(?:no\.?|number|#|id)|ref\.?\s*(?:no\.?|number|#)", "identifier"),
    "account_number": (r"account\s+(?:no\.?|number|#|id)", "identifier"),
    "contract_number": (r"contract\s+(?:no\.?|number|#)|contract\s+id", "identifier"),
    "invoice_number": (r"invoice\s+(?:no\.?|number|#)|bill\s+(?:no\.?|number|#)", "text"),
    "customer_number": (r"customer\s+(?:no\.?|number|#)", "text"),
    "customer_id": (r"customer\s+(?:id|identifier|code)", "text"),
    "service_point_id": (r"service\s+point\s+(?:no\.?|number|id)|service\s+(?:no\.?|number|id)", "text"),
    "installation_number": (r"installation\s+(?:no\.?|number|id)", "text"),
    "premise_number": (r"premise\s+(?:no\.?|number|id)", "text"),
    "meter_number": (r"meter\s+(?:no\.?|number|#)|meter\s+id", "text"),
    "issue_date": (r"issue\s+date|date\s+of\s+issue|issued\s+on|statement\s+date", "date"),
    "reading_date": (r"reading\s+date|meter\s+reading\s+date", "date"),
    "due_date": (r"due\s+date|payment\s+due|pay(?:ment)?\s+deadline|payable\s+by", "date"),
    "previous_billing_date": (r"previous\s+billing\s+date|prior\s+reading\s+date", "date"),
    "current_billing_date": (r"current\s+billing\s+date|present\s+reading\s+date", "date"),
    "consumption_period": (r"consumption\s+period|billing\s+days|period\s+of\s+consumption", "text"),
    "units_consumed_kwh": (
        r"units?\s*(?:consumed|used|billed|charged|consumption)?|consumed\s+units|"
        r"billable\s+units|current\s+month\s+units|current\s+units|"
        r"billed\s+kwh|total\s+units\s+consumed|kwh\s+consumed|kwh\s+used|"
        r"energy\s+(?:consumed|used|consumption)|consumption(?:\s*\(\s*kwh\s*\))?|"
        r"usage(?:\s*\(\s*kwh\s*\))?",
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
        r"cost\s+of\s+electricity|variable\s+charges|current\s+charges|energy\s+charge|"
        r"electricity\s+amount|energy\s+amount|base\s+charges?",
        "number",
    ),
    "previous_balance": (
        r"previous\s+balance|opening\s+balance|balance\s+brought\s+forward|"
        r"previous\s+dues?|arrears?",
        "number",
    ),
    "other_charges": (r"other\s+charges?|miscellaneous\s+charges?", "number"),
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
        r"total\s+(?:payable|amount\s+due|bill|amount)|amount\s+payable(?!\s+(?:after|within|before|from|by)\b)|"
        r"net\s+payable|bill\s+amount|payable\s+amount|grand\s+total",
        "number",
    ),
}

_FIELD_NAME_ALIASES = {
    "billingperiod": "billing_month",
    "billperiod": "billing_month",
    "billingcycle": "billing_month",
    "consumption": "units_consumed_kwh",
    "consumptionkwh": "units_consumed_kwh",
    "currentmonthunits": "units_consumed_kwh",
    "energyconsumed": "units_consumed_kwh",
    "units": "units_consumed_kwh",
    "unitsconsumed": "units_consumed_kwh",
    "unitsused": "units_consumed_kwh",
    "amountpayable": "total_payable",
    "billamount": "total_payable",
    "grandtotal": "total_payable",
    "netpayable": "total_payable",
    "totalamount": "total_payable",
    "totalamountdue": "total_payable",
    "consumerno": "consumer_number",
    "consumerid": "consumer_number",
    "refno": "reference_number",
    "referenceid": "reference_number",
    "accountno": "account_number",
    "accountid": "account_number",
}

_KNOWN_PROVIDERS = {
    "K-Electric": r"\bK[\s-]?Electric\b|\bKE\s+Electricity\b|\bKE\s+(?:NTN|GST)\b",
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


def _ocr_lines_from_data(data: dict[str, Any]) -> list[tuple[str, float]]:
    grouped_words: dict[tuple[str, str, str], list[tuple[str, float]]] = defaultdict(list)
    for index, value in enumerate(data["text"]):
        text = str(value).strip()
        if not text:
            continue
        try:
            confidence = float(data["conf"][index])
        except (TypeError, ValueError):
            confidence = -1.0
        key = (
            str(data["block_num"][index]),
            str(data["par_num"][index]),
            str(data["line_num"][index]),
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


def _spatial_bill_lines(
    image: Image.Image, data: dict[str, Any] | None = None
) -> list[tuple[str, float]]:
    if data is None:
        data = pytesseract.image_to_data(
            image,
            output_type=Output.DICT,
            config="--psm 11",
        )
    words: list[dict[str, Any]] = []
    for index, value in enumerate(data["text"]):
        text = str(value).strip()
        if not text:
            continue
        try:
            confidence = float(data["conf"][index])
        except (TypeError, ValueError):
            confidence = -1.0
        if confidence < 0:
            continue
        words.append(
            {
                "text": text,
                "left": int(data["left"][index]),
                "top": int(data["top"][index]),
                "width": int(data["width"][index]),
                "height": int(data["height"][index]),
                "confidence": confidence,
            }
        )
    if not words:
        return []

    scale = max(image.width / 1200, 0.6)
    row_tolerance = max(8, round(12 * scale))
    rows: list[list[dict[str, Any]]] = []
    for word in sorted(words, key=lambda item: (item["top"], item["left"])):
        row = next(
            (
                candidate
                for candidate in rows
                if abs(
                    word["top"]
                    - sum(item["top"] for item in candidate) / len(candidate)
                )
                <= row_tolerance
            ),
            None,
        )
        if row is None:
            rows.append([word])
        else:
            row.append(word)

    candidates: list[tuple[str, float]] = []

    def numeric_token(word: dict[str, Any]) -> float | None:
        if not re.fullmatch(r"\(?-?\d[\d,]*(?:\.\d+)?\)?", word["text"]):
            return None
        return _parse_number(word["text"])

    for row in rows:
        previous = next((word for word in row if re.search(r"previous", word["text"], re.I)), None)
        current = next((word for word in row if re.search(r"current", word["text"], re.I)), None)
        units = next((word for word in row if re.fullmatch(r"units?", word["text"], re.I)), None)
        has_kwh = any(re.search(r"kwh", word["text"], re.I) for word in row)
        if not (previous and current and units and has_kwh):
            continue

        columns = sorted(
            (
                (previous["left"] + previous["width"] / 2, "previous_meter_reading", previous),
                (current["left"] + current["width"] / 2, "current_meter_reading", current),
                (units["left"] + units["width"] / 2, "units_consumed_kwh", units),
            ),
            key=lambda item: item[0],
        )
        header_bottom = max(word["top"] + word["height"] for word in row)
        numeric_rows: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for word in words:
            if header_bottom - 2 * scale < word["top"] <= header_bottom + 45 * scale:
                if numeric_token(word) is not None:
                    row_key = round(word["top"] / row_tolerance)
                    numeric_rows[row_key].append(word)
        value_row = next(
            (
                sorted(items, key=lambda item: item["left"])
                for _, items in sorted(numeric_rows.items())
                if len(items) >= len(columns)
            ),
            None,
        )
        if value_row is None:
            continue
        for (_, field_name, label_word), value_word in zip(columns, value_row):
            value = numeric_token(value_word)
            if value is None:
                continue
            label = {
                "previous_meter_reading": "Previous Meter Reading",
                "current_meter_reading": "Current Meter Reading",
                "units_consumed_kwh": "Units Consumed",
            }[field_name]
            confidence = min(label_word["confidence"], value_word["confidence"])
            candidates.append((f"{label}: {value:g}", confidence))

    payable_keys = ("total_payable", "amount_due")
    for row in rows:
        ordered = sorted(row, key=lambda item: item["left"])
        row_text = " ".join(word["text"] for word in ordered)
        offsets: list[tuple[int, int, dict[str, Any]]] = []
        cursor = 0
        for word in ordered:
            offsets.append((cursor, cursor + len(word["text"]), word))
            cursor += len(word["text"]) + 1

        matches: list[tuple[str, re.Match[str]]] = []
        for field_name in payable_keys:
            pattern, _ = _FIELD_SPECS[field_name]
            match = re.search(pattern, row_text, re.IGNORECASE)
            if match:
                matches.append((field_name, match))
        matches.sort(key=lambda item: (item[1].start(), -len(item[1].group(0))))
        selected: list[tuple[str, re.Match[str]]] = []
        for match in matches:
            if any(
                match[1].start() < existing[1].end()
                and existing[1].start() < match[1].end()
                for existing in selected
            ):
                continue
            selected.append(match)

        for field_name, match in selected:
            label_words = [
                word
                for start, end, word in offsets
                if start < match.end() and match.start() < end
            ]
            if not label_words:
                continue
            label_left = min(word["left"] for word in label_words)
            label_right = max(word["left"] + word["width"] for word in label_words)
            label_center = (label_left + label_right) / 2
            label_bottom = max(word["top"] + word["height"] for word in label_words)
            possible_values = []
            for word in words:
                if numeric_token(word) is None:
                    continue
                center = word["left"] + word["width"] / 2
                vertical_distance = max(0, word["top"] - label_bottom)
                horizontal_distance = abs(center - label_center)
                same_row_right = (
                    abs(word["top"] - label_words[0]["top"]) <= row_tolerance
                    and center >= label_right - 5 * scale
                    and center <= label_right + 180 * scale
                )
                below_label = (
                    0 < vertical_distance <= 60 * scale
                    and horizontal_distance <= 180 * scale
                )
                if same_row_right or below_label:
                    possible_values.append(
                        (
                            horizontal_distance + vertical_distance * 0.8,
                            word,
                        )
                    )
            if not possible_values:
                continue
            _, value_word = min(possible_values, key=lambda item: item[0])
            value = numeric_token(value_word)
            if value is None:
                continue
            label = "Total Payable" if field_name == "total_payable" else "Amount Due"
            confidence = min(
                min(word["confidence"] for word in label_words),
                value_word["confidence"],
            )
            candidates.append((f"{label}: {value:g}", confidence))

    return candidates


def _zoomed_ocr_lines(
    image: Image.Image,
    processed: Image.Image,
    spatial_data: dict[str, Any],
) -> list[tuple[str, float]]:
    if image.width >= 800 or image.height >= 1200:
        return []

    gray = ImageOps.autocontrast(ImageOps.grayscale(image))
    enlarged = gray.resize(
        (image.width * 3, image.height * 3),
        Image.Resampling.LANCZOS,
    )
    lines: list[tuple[str, float]] = []
    identifier_regions: list[tuple[int, int, int, int, float]] = []
    for psm in (3, 4):
        data = pytesseract.image_to_data(
            enlarged, output_type=Output.DICT, config=f"--psm {psm}"
        )
        lines.extend(_ocr_lines_from_data(data))
        if psm == 3:
            for index, value in enumerate(data["text"]):
                text = str(value).strip().replace(",", "")
                if not re.fullmatch(r"\d{9,16}", text):
                    continue
                try:
                    confidence = float(data["conf"][index])
                except (TypeError, ValueError):
                    confidence = 0.0
                identifier_regions.append(
                    (
                        int(data["left"][index]),
                        int(data["top"][index]),
                        int(data["width"][index]),
                        int(data["height"][index]),
                        confidence,
                    )
                )

    scale_x = processed.width / image.width
    scale_y = processed.height / image.height
    rows: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for index, value in enumerate(spatial_data["text"]):
        text = str(value).strip()
        if not text:
            continue
        key = (
            str(spatial_data["block_num"][index]),
            str(spatial_data["par_num"][index]),
            str(spatial_data["line_num"][index]),
        )
        try:
            confidence = float(spatial_data["conf"][index])
        except (TypeError, ValueError):
            confidence = 0.0
        rows[key].append(
            {
                "text": text,
                "left": int(spatial_data["left"][index]),
                "top": int(spatial_data["top"][index]),
                "width": int(spatial_data["width"][index]),
                "height": int(spatial_data["height"][index]),
                "confidence": confidence,
            }
        )

    regions: list[tuple[str, tuple[int, int, int, int], float]] = []
    for row in rows.values():
        ordered = sorted(row, key=lambda word: word["left"])
        text = " ".join(word["text"] for word in ordered).casefold()
        bounds = (
            min(word["left"] for word in ordered),
            min(word["top"] for word in ordered),
            max(word["left"] + word["width"] for word in ordered),
            max(word["top"] + word["height"] for word in ordered),
        )
        confidence = min(word["confidence"] for word in ordered)
        if "electric" in text or "elec" in text:
            regions.append(("provider", bounds, confidence))
        if _DATE_PATTERN.search(text):
            regions.append(("date", bounds, confidence))
        tokens = re.findall(r"[a-z]+", text)
        has_amount = any(token.startswith("am") and len(token) >= 4 for token in tokens)
        has_payable = any("pay" in token for token in tokens)
        has_late_label = any(
            token in {"after", "atter", "aft", "due", "date", "within", "before"}
            for token in tokens
        )
        if has_amount and has_payable and not has_late_label:
            regions.append(("amount", bounds, confidence))

    selected_regions = (
        sorted(
            (region for region in regions if region[0] == "amount"),
            key=lambda region: region[1][1],
        )[:1]
        + sorted(
            (region for region in regions if region[0] == "date"),
            key=lambda region: region[1][1],
        )[:2]
        + sorted(
            (region for region in regions if region[0] == "provider"),
            key=lambda region: region[1][1],
        )[:1]
    )
    for kind, box, confidence in selected_regions:
        left, top, right, bottom = box
        left, right = round(left / scale_x), round(right / scale_x)
        top, bottom = round(top / scale_y), round(bottom / scale_y)
        margins = {
            "amount": (0.06, 0.30, 0.05, 0.05),
            "date": (0.10, 0.18, 0.16, 0.04),
            "provider": (0.04, 0.12, 0.04, 0.04),
        }[kind]
        crop = image.crop(
            (
                max(0, left - round(image.width * margins[0])),
                max(0, top - round(image.height * margins[2])),
                min(image.width, right + round(image.width * margins[1])),
                min(image.height, bottom + round(image.height * margins[3])),
            )
        )
        enhanced = ImageOps.autocontrast(ImageOps.grayscale(crop))
        if kind == "amount":
            enhanced = enhanced.filter(
                ImageFilter.UnsharpMask(radius=2, percent=200, threshold=2)
            )
        enhanced = enhanced.resize(
            (enhanced.width * 5, enhanced.height * 5),
            Image.Resampling.LANCZOS,
        )
        crop_data = pytesseract.image_to_data(
            enhanced, output_type=Output.DICT, config="--psm 6"
        )
        crop_lines = _ocr_lines_from_data(crop_data)
        lines.extend(crop_lines)
        if kind == "amount":
            crop_text = " ".join(line for line, _ in crop_lines)
            payable = re.search(
                r"(?i)(?:\b(?:rs|pkr|usd|eur|gbp)\.?\s*|[$€£]\s*)"
                r"(?P<value>\d[\d,]*(?:\.\d+)?)",
                crop_text,
            )
            if payable:
                number_confidence = max(
                    (
                        score
                        for line, score in crop_lines
                        if payable.group("value") in line.replace(",", "")
                    ),
                    default=0.0,
                )
                lines.append(
                    (
                        f"Amount Payable: {payable.group('value')}",
                        min(confidence, number_confidence),
                    )
                )

    for left, top, width, height, confidence in identifier_regions[:3]:
        crop = image.crop(
            (
                max(0, round(left / 3 - image.width * 0.18)),
                max(0, round(top / 3 - image.height * 0.10)),
                min(image.width, round((left + width) / 3 + image.width * 0.20)),
                min(image.height, round((top + height) / 3 + image.height * 0.10)),
            )
        )
        enhanced = ImageOps.autocontrast(ImageOps.grayscale(crop)).filter(
            ImageFilter.UnsharpMask(radius=2, percent=200, threshold=2)
        )
        enhanced = enhanced.resize(
            (enhanced.width * 5, enhanced.height * 5),
            Image.Resampling.LANCZOS,
        )
        crop_data = pytesseract.image_to_data(
            enhanced, output_type=Output.DICT, config="--psm 6"
        )
        crop_lines = _ocr_lines_from_data(crop_data)
        lines.extend(crop_lines)
        crop_text = " ".join(line for line, _ in crop_lines)
        identifier = re.search(r"(?<!\w)\d{9,16}(?!\w)", crop_text)
        if not identifier:
            continue
        label = next(
            (
                label
                for needle, label in (
                    ("consumer", "Consumer Number"),
                    ("reference", "Reference Number"),
                    ("account", "Account Number"),
                    ("contract", "Contract Number"),
                    ("customer", "Customer Number"),
                )
                if re.search(rf"\b{needle}\b", crop_text, re.IGNORECASE)
            ),
            None,
        )
        if label:
            label_confidence = max(
                (
                    score
                    for line, score in crop_lines
                    if re.search(
                        r"\b(?:account|consumer|reference|contract|customer)\b",
                        line,
                        re.IGNORECASE,
                    )
                ),
                default=confidence,
            )
            lines.append(
                (
                    f"{label}: {identifier.group(0)}",
                    min(confidence, label_confidence),
                )
            )

    return lines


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

    lines = _ocr_lines_from_data(result)
    try:
        spatial_data = pytesseract.image_to_data(
            processed,
            output_type=Output.DICT,
            config="--psm 11",
        )
        lines.extend(_spatial_bill_lines(processed, spatial_data))
        lines.extend(_zoomed_ocr_lines(image, processed, spatial_data))
    except (TesseractError, OSError) as error:
        raise BillReaderError(
            "Tesseract could not complete its layout-aware OCR pass."
        ) from error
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
    if kind == "identifier":
        value = line.strip(" \t:=-")
        grouped_amount = re.search(r"\s+\d{1,3}(?:,\d{3})+(?:\.\d+)?", value)
        if grouped_amount:
            value = value[:grouped_amount.start()].rstrip(" \t:=-")
        return value or None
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
            numeric_month = re.fullmatch(
                r"(?P<month>\d{1,2})[-/](?P<year>\d{4})", value
            )
            if numeric_month:
                return f"{numeric_month.group('year')}-{int(numeric_month.group('month')):02d}"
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
    number_text = re.sub(
        r"^\s*(?:rs\.?|pkr|usd|eur|gbp|[$€£])\s*",
        "",
        line,
        flags=re.IGNORECASE,
    )
    match = _NUMBER_PATTERN.match(number_text)
    return _parse_number(match.group("number")) if match else None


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
    priorities = dict.fromkeys(_FIELD_SPECS, 0)

    for line, ocr_confidence in lines:
        stripped_line = line.strip()
        if not stripped_line:
            continue

        reverse_units = re.search(
            r"(?P<value>\d[\d,]*(?:\.\d+)?)\s+units?\s*=\s*"
            r"(?:rs\.?|pkr|usd|eur|gbp|[$€£])",
            stripped_line,
            re.IGNORECASE,
        )
        if reverse_units:
            reverse_value = _parse_number(reverse_units.group("value"))
            if reverse_value is not None:
                _set_field(
                    fields,
                    "units_consumed_kwh",
                    reverse_value,
                    stripped_line,
                    ocr_confidence,
                )
                priorities["units_consumed_kwh"] = 5

        if fields["provider"]["value"] is None:
            for provider_name, provider_pattern in _KNOWN_PROVIDERS.items():
                if re.search(provider_pattern, stripped_line, re.IGNORECASE):
                    _set_field(fields, "provider", provider_name, stripped_line, ocr_confidence)
                    priorities["provider"] = 5
                    break

        matches: list[tuple[str, str, re.Match[str]]] = []
        for field_name, (label_pattern, _) in _FIELD_SPECS.items():
            label_match = re.search(
                rf"(?P<label>(?:{label_pattern}))(?=\s|[:=]|$)"
                rf"(?:\s*[:=]\s*|\s+-\s+|\s*)",
                stripped_line,
                re.IGNORECASE,
            )
            if label_match:
                matches.append((field_name, label_pattern, label_match))

        # Prefer the most specific label when aliases overlap, such as
        # "Taxes" and "Taxes and Duties" or "Current Month Units".
        matches.sort(
            key=lambda item: (
                item[2].start("label"),
                -len(item[2].group("label")),
            )
        )
        specific_matches: list[tuple[str, str, re.Match[str]]] = []
        for candidate in matches:
            start = candidate[2].start("label")
            end = candidate[2].end("label")
            overlaps = [
                index
                for index, selected in enumerate(specific_matches)
                if start < selected[2].end("label")
                and selected[2].start("label") < end
            ]
            if not overlaps:
                specific_matches.append(candidate)
                continue
            if all(
                end - start
                > selected[2].end("label") - selected[2].start("label")
                for index in overlaps
                for selected in (specific_matches[index],)
            ):
                for index in reversed(overlaps):
                    specific_matches.pop(index)
                specific_matches.append(candidate)
        matches = sorted(specific_matches, key=lambda item: item[2].start("label"))
        other_label_starts = [
            match.start()
            for match in re.finditer(r"\bdate\s*(?::|=)", stripped_line, re.IGNORECASE)
        ]
        for index, (field_name, _, label_match) in enumerate(matches):
            label_start = label_match.start("label")
            value_start = label_match.end()
            following_labels = [
                matches[index + 1][2].start("label")
                if index + 1 < len(matches)
                else len(stripped_line),
                *(
                    start
                    for start in other_label_starts
                    if start > value_start
                ),
            ]
            value_end = min(following_labels)
            value_text = stripped_line[value_start:value_end].strip(" \t:=")
            preceding_context = stripped_line[max(0, label_start - 30):label_start]
            if field_name == "units_consumed_kwh" and re.search(
                r"\b(?:slab|tariff|rate|mdi|demand)\s*$",
                preceding_context,
                re.IGNORECASE,
            ):
                continue
            if field_name == "units_consumed_kwh" and re.match(
                r"(?:per\s+unit|rate|tariff|slab|mdi|demand|meter|reading)\b",
                value_text,
                re.IGNORECASE,
            ):
                continue
            if field_name == "electricity_charges" and re.search(
                r"\b(?:usage|billing|payment)\s+history\b",
                stripped_line,
                re.IGNORECASE,
            ):
                continue
            _, kind = _FIELD_SPECS[field_name]
            value = _line_field_value(value_text, kind)
            if value is None:
                continue
            label_text = label_match.group("label").casefold()
            candidate_priority = 2
            if field_name == "units_consumed_kwh":
                candidate_priority = (
                    4
                    if re.search(r"kwh|consum|current\s+month|energy|usage", label_text)
                    else 1
                )
            elif field_name == "total_payable":
                candidate_priority = (
                    5 if re.search(r"total|net|grand", label_text) else 3
                )
            elif field_name == "amount_due":
                candidate_priority = 3
            current_value = fields[field_name]["value"]
            if current_value is not None and (
                candidate_priority < priorities[field_name]
                or (
                    candidate_priority == priorities[field_name]
                    and ocr_confidence <= float(fields[field_name]["confidence"]) * 100 / 0.98
                )
            ):
                continue
            _set_field(fields, field_name, value, stripped_line, ocr_confidence)
            priorities[field_name] = candidate_priority

    if fields["provider"]["value"] is None:
        document_text = "\n".join(line for line, _ in lines)
        has_ke_mark = re.search(r"\bK\s*E\b", document_text, re.IGNORECASE)
        has_electric_company = re.search(
            r"\belec\w*\b.{0,30}\b(?:lim\w*|timed|e[- ]?fill|ebill)\b",
            document_text,
            re.IGNORECASE,
        )
        if has_ke_mark and has_electric_company:
            ke_confidence = max(
                (score for line, score in lines if re.search(r"\bK\s*E\b", line, re.I)),
                default=0.0,
            )
            company_confidence = max(
                (
                    score
                    for line, score in lines
                    if re.search(
                        r"\belec\w*\b.{0,30}\b(?:lim\w*|timed|e[- ]?fill|ebill)\b",
                        line,
                        re.I,
                    )
                ),
                default=0.0,
            )
            _set_field(
                fields,
                "provider",
                "K-Electric",
                f"{has_ke_mark.group(0)} {has_electric_company.group(0)}",
                min(ke_confidence, company_confidence),
            )

    if fields["billing_month"]["value"] is None:
        for line, confidence in lines:
            date_match = _DATE_PATTERN.search(line)
            if not date_match:
                continue
            date_month = re.search(
                r"\b(?P<month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|"
                r"May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|"
                r"Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b",
                date_match.group(0),
                re.IGNORECASE,
            )
            date_year = re.search(r"\b\d{4}\b", date_match.group(0))
            if not date_month or not date_year:
                continue
            date_month_short = date_month.group("month")[:3].casefold()
            for bill_month in _MONTH_YEAR_OCR_PATTERN.finditer(line, date_match.end()):
                bill_month_short = bill_month.group("month")[:3].casefold()
                year = bill_month.group("year")
                year = f"20{year}" if len(year) == 2 else year
                differences = sum(
                    left != right
                    for left, right in zip(date_month_short, bill_month_short)
                ) + abs(len(date_month_short) - len(bill_month_short))
                if year != date_year.group(0) or differences > 1:
                    continue
                _set_field(
                    fields,
                    "billing_month",
                    f"{date_month_short.title()} {year}",
                    line,
                    confidence * 0.75,
                )
                break
            if fields["billing_month"]["value"] is not None:
                break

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


def _field_has_value(fields: dict[str, dict[str, Any]], field_name: str) -> bool:
    field = fields.get(field_name)
    return isinstance(field, dict) and field.get("value") not in (None, "")


def _normalize_field_name(field_name: str) -> str:
    compact_name = re.sub(r"[^a-z0-9]", "", field_name.casefold())
    return _FIELD_NAME_ALIASES.get(compact_name, field_name)


def _normalize_extracted_fields(
    fields: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    normalized = dict(fields)
    for source_name, source_field in fields.items():
        target_name = _normalize_field_name(source_name)
        if target_name == source_name:
            continue
        if not _field_has_value(normalized, target_name) and _field_has_value(
            fields, source_name
        ):
            normalized[target_name] = source_field
    return normalized


def _bill_review_issues(
    fields: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str]]:
    identifier_fields = (
        "consumer_number",
        "reference_number",
        "account_number",
        "contract_number",
        "customer_number",
        "customer_id",
    )
    payable_fields = (
        "total_payable",
        "amount_due",
        "amount_payable_before_due_date",
    )
    required_groups = (
        ("billing_month", ("billing_month",), "billing month"),
        ("connection_identifier", identifier_fields, "connection identifier"),
        ("units_consumed_kwh", ("units_consumed_kwh",), "units consumed"),
        ("total_payable", payable_fields, "total payable"),
    )

    missing: list[str] = []
    uncertain: list[str] = []
    for canonical_name, alternatives, label in required_groups:
        populated = [
            fields[name]
            for name in alternatives
            if _field_has_value(fields, name)
        ]
        if not populated:
            missing.append(canonical_name)
            continue
        if not any(item.get("confidence_status") == "high" for item in populated):
            uncertain.append(label)
    return missing, uncertain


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
    fields = _normalize_extracted_fields(_extract_fields(lines))
    missing_fields, uncertain_fields = _bill_review_issues(fields)
    warnings: list[str] = []
    if not extracted_text:
        warnings.append("No readable text was found in this document.")
    if missing_fields:
        warnings.append(
            "Important bill information was not found: "
            + ", ".join(
                {
                    "billing_month": "billing month",
                    "connection_identifier": "connection identifier",
                    "units_consumed_kwh": "units consumed",
                    "total_payable": "total payable",
                }[field_name]
                for field_name in missing_fields
            )
            + ". Review the document and fill these values in if known."
        )
    if uncertain_fields:
        warnings.append(
            "Please verify low- or medium-confidence important fields: "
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
