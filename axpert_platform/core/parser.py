from __future__ import annotations

import math
import re
from typing import Any

from .models import InverterAlertState, InverterSnapshot, InverterStaticInfo


MODEL_MAPPING = {
    "001": "VP-5000",
    "002": "VM-5000",
    "003": "VP-3000",
    "004": "VM-3000",
    "005": "MKS+-2000-48-LV-LY",
    "006": "Axpert MLV 3K-24",
    "007": "Axpert PLV 3K-24",
    "008": "Axpert MKS 3KP",
    "009": "Axpert KS 3KP",
    "010": "Axpert MKS 5KP",
    "011": "Axpert KS 5KP",
    "012": "Axpert MKS 4K/5K 64VDC",
    "013": "Axpert KS 4K/5K 64VDC",
    "014": "Axpert MKS 4K/5K",
    "015": "Axpert KS 4K/5K",
    "016": "ALFA M-5000",
    "017": "ALFA P-5000",
    "018": "Axpert Plus Duo/Tri 5KVA",
    "019": "Axpert EPS 5KW",
    "020": "Axpert EPS M-5KW",
    "021": "Axpert EPS 33-5KW",
    "022": "Axpert MKS II 5KW",
    "023": "AXPERT KING 5KW",
    "024": "AXPERT KING 3KW",
    "025": "APT MKS II 5KW (Feed-in grid)",
    "026": "Axpert MLV 5KW-48V",
    "027": "AXPERT VMIII",
    "028": "APT VMIII 3.2KW (Feed-in grid)",
    "029": "AXPERT VMII",
    "030": "Fusion VMII (Feed-in grid)",
    "031": "Phocos MKS II 5KW",
    "032": "Axpert MKS Zero LV 0.7KW",
    "033": "Axpert MKS Zero LV 1.4KW",
    "034": "Axpert MKS Zero LV 2.6KW",
    "035": "AXPERT KING 5KW (Energy)",
    "036": "AXPERT KING 3KW (Energy)",
    "037": "AXPERT VMIII (Energy)",
    "038": "Phocos MKS II 5KW (Energy)",
    "039": "Phocos MKS II 5KW LV",
    "040": "Axpert SE 3.5K",
    "041": "Axpert SE 5.5K",
    "042": "AXPERT MKS III 5KW",
    "043": "MAX 3.6K",
    "044": "MAX 7.2K",
    "045": "MAX 5K LV",
}


def parse_general_status(raw: str) -> dict[str, Any]:
    parts = re.findall(r"-?\d+(?:\.\d+)?", raw)
    if len(parts) < 17:
        raise ValueError(f"QPIGS response too short: {raw}")

    classic_layout = float(parts[1]) <= 100
    if classic_layout:
        data: dict[str, Any] = {
            "grid_voltage": float(parts[0]),
            "grid_frequency": float(parts[1]),
            "ac_output_voltage": float(parts[2]),
            "ac_output_frequency": float(parts[3]),
            "ac_output_apparent_power": int(parts[4]),
            "ac_output_active_power": int(parts[5]),
            "output_load_percent": int(parts[6]),
            "bus_voltage": int(parts[7]),
            "battery_voltage": float(parts[8]),
            "battery_charging_current": int(parts[9]),
            "battery_capacity": _parse_percent(parts[10]),
            "heat_sink_temperature": int(parts[11]),
            "pv_input_current": float(parts[12]),
            "pv_input_voltage": float(parts[13]),
            "scc_voltage": float(parts[14]),
            "battery_discharge_current": int(parts[15]),
            "status_binary": parts[16],
        }
        if len(parts) > 19:
            data["pv_charging_power"] = int(parts[19])
    else:
        data = {
            # Incomplete/unknown layouts do not establish grid voltage. A lost
            # HID report leaves the tail of frequency (e.g. 9.9) here.
            "grid_voltage": None,
            "grid_frequency": None,
            "ac_output_voltage": float(parts[1]),
            "ac_output_frequency": float(parts[2]),
            "ac_output_apparent_power": int(parts[3]),
            "ac_output_active_power": int(parts[4]),
            "output_load_percent": int(parts[5]),
            "bus_voltage": int(parts[6]),
            "battery_voltage": float(parts[7]),
            "battery_charging_current": int(parts[8]),
            "battery_capacity": _parse_percent(parts[9]),
            "heat_sink_temperature": int(parts[10]),
            "pv_input_current": float(parts[11]),
            "pv_input_voltage": float(parts[12]),
            "scc_voltage": float(parts[13]),
            "battery_discharge_current": int(parts[14]),
            "status_binary": parts[15],
        }
        if len(parts) > 18:
            data["pv_charging_power"] = int(parts[18])
    # NOTE: add_derived_metrics is NOT called here — caller must call it after
    # merging any additional string data (e.g. QPIGS2) so pv2 power is included.
    return data


def _parse_percent(value: str) -> int | float:
    parsed = float(value)
    return int(parsed) if parsed.is_integer() else round(parsed, 1)


def parse_rated_information(raw: str) -> dict[str, Any]:
    parts = re.findall(r"-?\d+(?:\.\d+)?", raw)
    if len(parts) < 17:
        raise ValueError(f"QPIRI response too short: {raw}")

    shifted_layout = float(parts[0]) < 20 and float(parts[1]) > 100
    if shifted_layout:
        offsets = {
            "ac_output_voltage": 1,
            "ac_output_frequency": 2,
            "battery_nominal_voltage": 6,
            "battery_recharge_voltage": 7,
            "battery_cutoff_voltage": 8,
            "battery_bulk_voltage": 9,
            "battery_float_voltage": 10,
            "battery_type": 11,
            "max_ac_charging_current": 12,
            "max_charging_current": 13,
            "ac_input_range": 14,
            "output_source_priority": 15,
            "charger_source_priority": 16,
            "machine_type": 18,
            "battery_redischarge_voltage": 21,
            "max_battery_discharge_current": 26,
            "battery_recharge_capacity": 27,
            "battery_redischarge_capacity": 28,
            "battery_cutoff_capacity": 29,
        }
    else:
        offsets = {
            "ac_output_voltage": 2,
            "ac_output_frequency": 3,
            "battery_nominal_voltage": 7,
            "battery_recharge_voltage": 8,
            "battery_cutoff_voltage": 9,
            "battery_bulk_voltage": 10,
            "battery_float_voltage": 11,
            "battery_type": 12,
            "max_ac_charging_current": 13,
            "max_charging_current": 14,
            "ac_input_range": 15,
            "output_source_priority": 16,
            "charger_source_priority": 17,
            "machine_type": 19,
            "battery_redischarge_voltage": 22,
            "max_battery_discharge_current": 27,
            "battery_recharge_capacity": 28,
            "battery_redischarge_capacity": 29,
            "battery_cutoff_capacity": 30,
        }

    data: dict[str, Any] = {}
    if len(parts) > offsets["ac_output_voltage"]:
        data["ac_output_voltage"] = float(parts[offsets["ac_output_voltage"]])
    if len(parts) > offsets["ac_output_frequency"]:
        data["ac_output_frequency"] = float(parts[offsets["ac_output_frequency"]])
    if len(parts) > offsets["battery_nominal_voltage"]:
        data["battery_nominal_voltage"] = float(parts[offsets["battery_nominal_voltage"]])
    if len(parts) > offsets["battery_recharge_voltage"]:
        data["battery_recharge_voltage"] = float(parts[offsets["battery_recharge_voltage"]])
    if len(parts) > offsets["battery_cutoff_voltage"]:
        data["battery_cutoff_voltage"] = float(parts[offsets["battery_cutoff_voltage"]])
    if len(parts) > offsets["battery_bulk_voltage"]:
        data["battery_bulk_voltage"] = float(parts[offsets["battery_bulk_voltage"]])
    if len(parts) > offsets["battery_float_voltage"]:
        data["battery_float_voltage"] = float(parts[offsets["battery_float_voltage"]])
    if len(parts) > offsets["battery_type"]:
        data["battery_type"] = parts[offsets["battery_type"]]
    if len(parts) > offsets["max_ac_charging_current"]:
        data["max_ac_charging_current"] = int(parts[offsets["max_ac_charging_current"]])
    if len(parts) > offsets["max_charging_current"]:
        data["max_charging_current"] = int(parts[offsets["max_charging_current"]])
    if len(parts) > offsets["ac_input_range"]:
        data["ac_input_range"] = parts[offsets["ac_input_range"]]
    if len(parts) > offsets["output_source_priority"]:
        data["output_source_priority"] = parts[offsets["output_source_priority"]]
    if len(parts) > offsets["charger_source_priority"]:
        data["charger_source_priority"] = parts[offsets["charger_source_priority"]]
    if len(parts) > offsets["machine_type"]:
        data["machine_type"] = parts[offsets["machine_type"]]
    if len(parts) > offsets["battery_redischarge_voltage"]:
        data["battery_redischarge_voltage"] = float(parts[offsets["battery_redischarge_voltage"]])
    if len(parts) > offsets["max_battery_discharge_current"]:
        data["max_battery_discharge_current"] = int(float(parts[offsets["max_battery_discharge_current"]]))
    for key in ("battery_recharge_capacity", "battery_redischarge_capacity", "battery_cutoff_capacity"):
        if len(parts) > offsets[key]:
            data[key] = int(float(parts[offsets[key]]))
    return data


def normalize_firmware(raw: str) -> str:
    match = re.search(r"(\d+\.\d+)", raw)
    if match:
        return match.group(1)
    if "VERFW:" in raw:
        return raw.split("VERFW:", 1)[1]
    return raw.strip() or "Unknown"


def normalize_model_name(model_id: str | None) -> str | None:
    if not model_id:
        return None
    code = model_id.replace("(", "").strip()
    return MODEL_MAPPING.get(code, code)


def parse_mode(raw: str | None) -> str | None:
    if not raw:
        return None
    match = re.search(r"[A-Z]", raw)
    return match.group(0) if match else raw.strip()


def normalize_warnings(raw: str | None) -> str:
    if not raw:
        return ""
    bits = "".join(re.findall(r"[01]", raw))
    return bits or raw.strip()


def parse_pv_string2_status(raw: str) -> dict[str, Any]:
    """Parse QPIGS2 response: 'III.I VVV.V WWWWW' — PV2 current (A), voltage (V), power (W).

    Some firmware / CRC recovery omits the voltage field (2-field response).
    In that case voltage is returned as 0 and the caller should substitute
    a cached last-known-good value.
    """
    parts = re.findall(r"-?\d+(?:\.\d+)?", raw)
    if len(parts) < 2:
        return {}

    if len(parts) >= 3:
        current = float(parts[0])
        voltage = float(parts[1])
        power = float(parts[2])
    else:
        current = float(parts[0])
        power = float(parts[1])
        voltage = 0.0  # caller will fill from cache

    return {
        "pv2_input_current": round(current, 1),
        "pv2_input_voltage": round(voltage, 1),
        "pv2_charging_power": round(power, 1),
    }


def add_derived_metrics(data: dict[str, Any]) -> None:
    # PV string 1
    pv1_power = float(data.get("pv_charging_power", 0) or 0)
    if pv1_power == 0:
        pv1_power = float(data.get("pv_input_voltage", 0) or 0) * float(data.get("pv_input_current", 0) or 0)
    data["pv_power"] = round(pv1_power, 1)

    # PV string 2 (added by client if QPIGS2 is supported)
    pv2_power = float(data.get("pv2_charging_power", 0) or 0)
    data["pv2_power"] = round(pv2_power, 1)

    # Combined PV power across both strings
    data["pv_total_power"] = round(pv1_power + pv2_power, 1)

    apparent = float(data.get("ac_output_apparent_power", 0) or 0)
    active = float(data.get("ac_output_active_power", 0) or 0)
    voltage = float(data.get("ac_output_voltage", 0) or 0)

    data["output_current"] = round(apparent / voltage, 1) if voltage else 0.0
    reactive_sq = max(0.0, apparent**2 - active**2)
    data["reactive_power"] = round(math.sqrt(reactive_sq), 1)
    data["power_factor"] = round(min((active / apparent) * 100.0, 100.0), 1) if apparent else 0.0

    battery_voltage = float(data.get("battery_voltage", 0) or 0)
    charge_power = battery_voltage * float(data.get("battery_charging_current", 0) or 0)
    discharge_power = battery_voltage * float(data.get("battery_discharge_current", 0) or 0)
    data["battery_charge_power"] = round(charge_power, 1)
    data["battery_discharge_power"] = round(discharge_power, 1)

    grid_voltage = float(data.get("grid_voltage", 0) or 0)
    # Compute grid power using energy balance. Always compute it;
    # the formula is valid as long as both PV strings are accounted for.
    total_pv = pv1_power + pv2_power
    grid_power = active + charge_power - discharge_power - total_pv
    data["grid_power"] = round(max(grid_power, 0.0), 1)
    data["grid_current"] = round(data["grid_power"] / grid_voltage, 1) if grid_voltage >= 10 else 0.0


def build_snapshot(
    metrics: dict[str, Any],
    static_info: InverterStaticInfo,
    warnings: str = "",
    mode: str | None = None,
) -> InverterSnapshot:
    alerts = InverterAlertState(
        warnings=warnings,
        mode=mode,
        status_binary=metrics.get("status_binary"),
    )
    return InverterSnapshot(metrics=metrics, alerts=alerts, static_info=static_info)
