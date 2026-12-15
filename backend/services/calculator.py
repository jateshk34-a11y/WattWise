"""User-input electricity bill calculations; no tariffs or taxes are assumed."""

from decimal import Decimal, DecimalException, InvalidOperation
import math
from numbers import Real
from typing import TypeAlias


NumericInput: TypeAlias = int | float | Decimal


def _to_decimal(
    name: str,
    value: NumericInput | None,
    *,
    allow_negative: bool = False,
) -> Decimal:
    if value is None:
        raise ValueError(
            f"{name} is required; enter a value (use 0 if it does not apply)."
        )
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise TypeError(f"{name} must be an integer or a real number.")

    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"{name} must be a finite number.") from error

    if not amount.is_finite():
        raise ValueError(f"{name} must be a finite number.")
    if not allow_negative and amount < 0:
        raise ValueError(f"{name} cannot be negative.")
    return amount


def _to_finite_float(name: str, value: Decimal) -> float:
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} is outside the supported numeric range.") from error
    if not math.isfinite(result):
        raise ValueError(f"{name} is outside the supported numeric range.")
    return result


def calculate_electricity_charges(
    units_consumed: NumericInput | None,
    per_unit_rate: NumericInput | None,
) -> float:
    """Return kWh multiplied by the user-supplied rate per kWh."""
    units = _to_decimal("Units consumed (kWh)", units_consumed)
    rate = _to_decimal("Per-unit rate", per_unit_rate)
    try:
        charges = units * rate
    except DecimalException as error:
        raise ValueError(
            "Electricity charges are outside the supported numeric range."
        ) from error
    return _to_finite_float("Electricity charges", charges)


def calculate_fixed_charges(fixed_charges: NumericInput | None) -> float:
    """Return fixed charges as supplied by the user."""
    return _to_finite_float(
        "Fixed charges",
        _to_decimal("Fixed charges", fixed_charges),
    )


def calculate_taxes(taxes: NumericInput | None) -> float:
    """Return a user-supplied tax amount; this function applies no tax rate."""
    return _to_finite_float("Taxes", _to_decimal("Taxes", taxes))


def calculate_adjustments(adjustments: NumericInput | None) -> float:
    """Return a user-supplied adjustment; negative values represent credits."""
    return _to_finite_float(
        "Additional adjustments",
        _to_decimal("Additional adjustments", adjustments, allow_negative=True),
    )


def calculate_total_bill(
    electricity_charges: NumericInput | None,
    fixed_charges: NumericInput | None,
    taxes: NumericInput | None,
    adjustments: NumericInput | None,
) -> float:
    """Sum the supplied bill components without applying tariffs or tax rates."""
    electricity = _to_decimal("Electricity charges", electricity_charges)
    fixed = _to_decimal("Fixed charges", fixed_charges)
    tax = _to_decimal("Taxes", taxes)
    adjustment = _to_decimal(
        "Additional adjustments",
        adjustments,
        allow_negative=True,
    )
    try:
        total = electricity + fixed + tax + adjustment
    except DecimalException as error:
        raise ValueError("Total payable is outside the supported numeric range.") from error
    return _to_finite_float("Total payable", total)


def calculate_bill(
    units_consumed: NumericInput | None,
    per_unit_rate: NumericInput | None,
    fixed_charges: NumericInput | None,
    taxes: NumericInput | None,
    adjustments: NumericInput | None,
) -> dict[str, float]:
    """Calculate a complete estimated bill and return its itemized breakdown.

    All five inputs are required. Supply zero explicitly for any component that
    does not apply. Taxes are an amount, not a percentage or tax rate.
    """
    units = _to_decimal("Units consumed (kWh)", units_consumed)
    rate = _to_decimal("Per-unit rate", per_unit_rate)
    electricity = calculate_electricity_charges(units, rate)
    fixed = calculate_fixed_charges(fixed_charges)
    tax = calculate_taxes(taxes)
    adjustment = calculate_adjustments(adjustments)
    total = calculate_total_bill(electricity, fixed, tax, adjustment)

    return {
        "units_consumed_kwh": _to_finite_float("Units consumed (kWh)", units),
        "per_unit_rate": _to_finite_float("Per-unit rate", rate),
        "electricity_charges": electricity,
        "fixed_charges": fixed,
        "taxes": tax,
        "adjustments": adjustment,
        "total_payable": total,
    }
