from __future__ import annotations


FOUR_DIGIT_UTILITY_CHARGING_CURRENT_MODEL_IDS = frozenset({"056"})


def build_utility_charging_current_command(current: int, model_id: str | None = None) -> str:
    """Build the model-specific Voltronic utility charging-current command."""
    current_value = int(current)
    if current_value < 0 or current_value > 999:
        raise ValueError("Utility charging current must fit in three digits")

    payload = f"{current_value:03d}"
    normalized_model_id = str(model_id or "").strip().lstrip("(")
    if normalized_model_id in FOUR_DIGIT_UTILITY_CHARGING_CURRENT_MODEL_IDS:
        payload = f"0{payload}"
    return f"MUCHGC{payload}"
