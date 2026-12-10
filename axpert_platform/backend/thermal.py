from __future__ import annotations

from typing import Any


THERMAL_WARNING_C = 65.0
THERMAL_CRITICAL_C = 75.0
THERMAL_CRITICAL_RESET_C = 70.0
THERMAL_RECOVERY_C = 60.0


def metric_float(metrics: dict[str, Any], key: str) -> float | None:
    value = metrics.get(key)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def warning_bit_active(alerts: dict[str, Any], bit: int) -> bool:
    warnings = str(alerts.get("warnings") or "").strip()
    return bit < len(warnings) and warnings[bit] == "1"


def thermal_level(temperature: float, previous: str = "normal") -> str:
    if temperature >= THERMAL_CRITICAL_C:
        return "critical"
    if previous == "critical" and temperature > THERMAL_CRITICAL_RESET_C:
        return "critical"
    if temperature >= THERMAL_WARNING_C:
        return "warning"
    if previous in {"warning", "critical"} and temperature > THERMAL_RECOVERY_C:
        return "warning"
    return "normal"


def thermal_context(metrics: dict[str, Any]) -> str:
    temperature = metric_float(metrics, "heat_sink_temperature")
    load_percent = metric_float(metrics, "output_load_percent")
    load_power = metric_float(metrics, "ac_output_active_power")
    parts: list[str] = []
    if temperature is not None:
        parts.append(f"heat sink {temperature:.1f} C")
    if load_percent is not None:
        parts.append(f"load {load_percent:.0f}%")
    if load_power is not None:
        parts.append(f"output {load_power:.0f} W")
    return ", ".join(parts) if parts else "live operating values unavailable"


__all__ = [
    "THERMAL_CRITICAL_C",
    "THERMAL_CRITICAL_RESET_C",
    "THERMAL_RECOVERY_C",
    "THERMAL_WARNING_C",
    "metric_float",
    "thermal_context",
    "thermal_level",
    "warning_bit_active",
]
