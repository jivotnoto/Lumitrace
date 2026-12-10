from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any, Iterable


BATTERY_FIELDS = {
    "battery_soc_min", "battery_soc_max", "battery_soc_start", "battery_soc_end",
    "battery_charge_peak_w", "battery_charge_peak_at", "battery_discharge_peak_w",
    "battery_discharge_peak_at", "battery_history_samples",
}


def number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def battery_values(metrics: dict[str, Any]) -> dict[str, float | None]:
    result = {}
    voltage = number(metrics.get("battery_voltage"))
    for direction, current_key in (("charge", "battery_charging_current"), ("discharge", "battery_discharge_current")):
        power = number(metrics.get(f"battery_{direction}_power"))
        current = number(metrics.get(current_key))
        if power is None and voltage is not None and voltage > 0 and current is not None:
            power = voltage * current
        result[direction] = power if power is not None and power >= 0 else None
    soc = number(metrics.get("battery_capacity"))
    result["soc"] = soc if soc is not None and 0 <= soc <= 100 else None
    current = number(metrics.get("battery_discharge_current"))
    result["discharge_a"] = current if current is not None and current >= 0 else None
    return result


def sample_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None


def analyze_battery_history(history: Iterable[dict[str, Any]], *, detail: bool = False, threshold_w: float = 2000, resolution_seconds: int = 60) -> dict[str, Any]:
    summary = {key: None for key in BATTERY_FIELDS}
    summary["battery_history_samples"] = 0
    minutes: dict[str, dict[str, Any]] = {}
    energy = {"charged_kwh": 0.0, "discharged_kwh": 0.0}
    observed_seconds = 0.0
    gap_seconds = 0.0
    previous = None
    first = last = None
    for sample in history:
        timestamp = sample_time(sample.get("collected_at"))
        if timestamp is None:
            previous = None
            continue
        if sample.get("stale"):
            if detail and resolution_seconds == 0:
                minutes[timestamp.isoformat()] = {"collected_at": timestamp.isoformat(), "soc": None, "charge_peak_w": None, "discharge_peak_w": None}
            previous = None
            continue
        values = battery_values(sample.get("metrics") or {})
        if all(values[key] is None for key in ("charge", "discharge", "soc")):
            previous = None
            continue
        stamp = timestamp.isoformat()
        first = first or stamp
        last = stamp
        summary["battery_history_samples"] += 1
        soc = values["soc"]
        if soc is not None:
            if summary["battery_soc_start"] is None:
                summary["battery_soc_start"] = soc
            summary["battery_soc_end"] = soc
            for suffix, select in (("min", min), ("max", max)):
                key = f"battery_soc_{suffix}"
                summary[key] = soc if summary[key] is None else select(summary[key], soc)
        for direction in ("charge", "discharge"):
            key = f"battery_{direction}_peak_w"
            power = values[direction]
            if power is not None and (summary[key] is None or power > summary[key]):
                summary[key] = power
                summary[f"battery_{direction}_peak_at"] = stamp
        if not detail:
            continue
        if previous:
            elapsed = (timestamp - previous[0]).total_seconds()
            if 0 < elapsed <= 300:
                if all(values[key] is not None and previous[1][key] is not None for key in ("charge", "discharge")):
                    observed_seconds += elapsed
                    for direction, output in (("charge", "charged_kwh"), ("discharge", "discharged_kwh")):
                        energy[output] += (values[direction] + previous[1][direction]) * 0.5 * elapsed / 3_600_000
            elif elapsed > 300:
                gap_seconds += elapsed
                if resolution_seconds == 0:
                    gap_stamp = datetime.fromtimestamp(previous[0].timestamp() + 1, UTC).isoformat()
                    minutes[gap_stamp] = {"collected_at": gap_stamp, "soc": None, "charge_peak_w": None, "discharge_peak_w": None}
        previous = (timestamp, values)
        minute = timestamp.isoformat() if resolution_seconds == 0 else datetime.fromtimestamp(int(timestamp.timestamp()) // resolution_seconds * resolution_seconds, UTC).isoformat()
        point = minutes.setdefault(minute, {
            "collected_at": minute, "soc": None, "soc_min": None, "soc_max": None,
            "charge_peak_w": None, "discharge_peak_w": None,
            "discharge_peak_at": None, "discharge_peak_soc": None, "discharge_peak_a": None,
        })
        if soc is not None:
            point["soc"] = soc
            point["soc_min"] = soc if point["soc_min"] is None else min(point["soc_min"], soc)
            point["soc_max"] = soc if point["soc_max"] is None else max(point["soc_max"], soc)
        for direction in ("charge", "discharge"):
            key = f"{direction}_peak_w"
            power = values[direction]
            if power is not None and (point[key] is None or power > point[key]):
                point[key] = power
                if direction == "discharge":
                    point.update(discharge_peak_at=stamp, discharge_peak_soc=soc, discharge_peak_a=values["discharge_a"])
    if not detail:
        return summary
    peaks = sorted(
        (point for point in minutes.values() if point["discharge_peak_w"] is not None and point["discharge_peak_w"] > 0 and point["discharge_peak_w"] >= threshold_w),
        key=lambda point: point["discharge_peak_w"], reverse=True,
    )
    return {
        "summary": {**summary, **{key: round(value, 3) for key, value in energy.items()}},
        "series": list(minutes.values()), "high_discharge_intervals": peaks[:100],
        "matching_intervals": len(peaks), "threshold_w": threshold_w, "resolution_seconds": resolution_seconds,
        "coverage": {"first_sample": first, "last_sample": last, "observed_seconds": observed_seconds, "gap_seconds": gap_seconds},
    }


def aggregate_battery_stats(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(rows)
    result = {key: None for key in BATTERY_FIELDS}
    result["battery_history_samples"] = sum(int(row.get("battery_history_samples") or 0) for row in rows)
    for suffix, select in (("min", min), ("max", max)):
        values = [number(row.get(f"battery_soc_{suffix}")) for row in rows]
        values = [value for value in values if value is not None]
        result[f"battery_soc_{suffix}"] = select(values) if values else None
    for suffix, candidates in (("start", rows), ("end", reversed(rows))):
        result[f"battery_soc_{suffix}"] = next((row.get(f"battery_soc_{suffix}") for row in candidates if row.get(f"battery_soc_{suffix}") is not None), None)
    for direction in ("charge", "discharge"):
        key = f"battery_{direction}_peak_w"
        candidates = [row for row in rows if number(row.get(key)) is not None]
        if candidates:
            peak = max(candidates, key=lambda row: float(row[key]))
            result[key] = peak[key]
            result[f"battery_{direction}_peak_at"] = peak.get(f"battery_{direction}_peak_at")
    return result
