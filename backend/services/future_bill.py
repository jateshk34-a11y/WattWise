"""Future bill estimates from predicted usage and user-provided bill values."""

from collections.abc import Mapping

from backend.services.calculator import NumericInput, calculate_bill
from backend.services.validators import validate_numeric_value


def estimate_future_bill(
    prediction: Mapping[str, object],
    *,
    per_unit_rate: NumericInput | None,
    fixed_charges: NumericInput | None = None,
    taxes: NumericInput | None = None,
    adjustments: NumericInput | None = None,
) -> dict[str, float]:
    """Estimate a future bill, excluding optional amounts the user leaves blank."""
    if not isinstance(prediction, Mapping):
        raise TypeError("Consumption prediction must be a mapping.")
    if prediction.get("status") != "predicted":
        raise ValueError(
            "A future bill estimate requires an available consumption prediction."
        )

    predicted_units = validate_numeric_value(
        "Predicted consumption (kWh)",
        prediction.get("predicted_consumption_kwh"),
        required=True,
    )
    if predicted_units is None:
        raise ValueError("Predicted consumption (kWh) is required.")

    return calculate_bill(
        units_consumed=predicted_units,
        per_unit_rate=per_unit_rate,
        fixed_charges=0 if fixed_charges is None else fixed_charges,
        taxes=0 if taxes is None else taxes,
        adjustments=0 if adjustments is None else adjustments,
    )
