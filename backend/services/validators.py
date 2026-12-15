"""Validation helpers for confirmed electricity bill history."""

from datetime import datetime
from decimal import Decimal, DecimalException, InvalidOperation
import math
from numbers import Real


_BILLING_PERIOD_FORMATS = ("%Y-%m", "%Y/%m", "%B %Y", "%b %Y")


def validate_billing_period(value: object) -> str:
    """Return a confirmed billing month in canonical YYYY-MM form."""
    if not isinstance(value, str):
        raise TypeError("Billing period must be entered as a month and year.")
    text = value.strip()
    if not text:
        raise ValueError("Billing period is required.")

    for date_format in _BILLING_PERIOD_FORMATS:
        try:
            period = datetime.strptime(text, date_format)
        except ValueError:
            continue
        return period.strftime("%Y-%m")
    raise ValueError(
        "Billing period must identify one month, such as 2026-05 or May 2026."
    )


def billing_period_index(value: object) -> int:
    """Return a sortable month index for a validated billing period."""
    year, month = (int(part) for part in validate_billing_period(value).split("-"))
    return year * 12 + month


def next_billing_period(value: object) -> str:
    """Return the calendar month immediately after a validated billing period."""
    year, month = (int(part) for part in validate_billing_period(value).split("-"))
    if month == 12:
        return f"{year + 1:04d}-01"
    return f"{year:04d}-{month + 1:02d}"


def are_consecutive_billing_periods(first: object, second: object) -> bool:
    """Return whether two validated periods are exactly one calendar month apart."""
    return billing_period_index(second) - billing_period_index(first) == 1


def validate_numeric_value(
    field_name: str,
    value: object,
    *,
    required: bool = False,
    allow_negative: bool = False,
) -> float | None:
    """Validate a finite numeric value and return its database-safe float form."""
    if value is None:
        if required:
            raise ValueError(f"{field_name} is required.")
        return None
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise TypeError(f"{field_name} must be a number.")

    try:
        amount = Decimal(str(value))
    except (DecimalException, ValueError) as error:
        raise ValueError(f"{field_name} must be a finite number.") from error
    if not amount.is_finite():
        raise ValueError(f"{field_name} must be a finite number.")
    if amount < 0 and not allow_negative:
        raise ValueError(f"{field_name} cannot be negative.")

    try:
        result = float(amount)
    except OverflowError as error:
        raise ValueError(f"{field_name} is outside the supported numeric range.") from error
    if not math.isfinite(result):
        raise ValueError(f"{field_name} is outside the supported numeric range.")
    return result
