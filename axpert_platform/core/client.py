from __future__ import annotations

import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)

from .models import CommandRequest, InverterSnapshot, InverterStaticInfo
from .parser import (
    add_derived_metrics,
    build_snapshot,
    normalize_firmware,
    normalize_model_name,
    normalize_warnings,
    parse_general_status,
    parse_mode,
    parse_pv_string2_status,
    parse_rated_information,
)
from .protocol import AxpertProtocol


class AxpertClient:
    """High-level inverter client backed by the reusable protocol layer."""

    def __init__(self, protocol: AxpertProtocol | None = None):
        self.protocol = protocol or AxpertProtocol()
        self._static_info: InverterStaticInfo | None = None
        self._last_pv2_voltage: float = 0.0
        self._last_pv2_current: float = 0.0

    def connect(self) -> bool:
        self.protocol.send_command("QMOD")
        return True

    def read_static_info(self) -> InverterStaticInfo:
        if self._static_info is not None:
            return self._static_info
        firmware_version = normalize_firmware(self.protocol.send_command("QVFW"))
        model_id = self.protocol.send_command("QGMN")
        rated_information = parse_rated_information(self.protocol.send_command("QPIRI"))
        self._static_info = InverterStaticInfo(
            firmware_version=firmware_version,
            model_id=model_id,
            model_name=normalize_model_name(model_id),
            rated_information=rated_information,
        )
        return self._static_info

    def read_rated_information(self) -> dict[str, Any]:
        """Always read fresh QPIRI (no cache) to get current inverter settings."""
        return parse_rated_information(self.protocol.send_command("QPIRI"))

    def read_warnings(self) -> str:
        return normalize_warnings(self.protocol.send_command("QPIWS"))

    def read_snapshot(self) -> InverterSnapshot:
        static_info = self.read_static_info()
        # Always read fresh QPIRI to get current settings (priorities, voltages, etc.)
        rated_information = self.read_rated_information()
        static_info = InverterStaticInfo(
            firmware_version=static_info.firmware_version,
            model_id=static_info.model_id,
            model_name=static_info.model_name,
            rated_information=rated_information,
        )
        metrics = parse_general_status(self.protocol.send_command("QPIGS"))
        # Try PV string 2 — not all inverters support QPIGS2; ignore silently if not.
        # USB HID sometimes drops an 8-byte frame, losing the voltage field.
        # Retry up to 3 times to get a clean 3-field response.
        try:
            pv2 = None
            for _attempt in range(3):
                pv2_raw = self.protocol.send_command("QPIGS2")
                pv2 = parse_pv_string2_status(pv2_raw)
                if not pv2:
                    break  # command not supported
                v = pv2.get("pv2_input_voltage", 0)
                if 50.0 <= v <= 600.0:
                    # Good response — cache voltage and current
                    self._last_pv2_voltage = v
                    self._last_pv2_current = pv2.get("pv2_input_current", 0)
                    break
                # Bad or missing voltage — try again
            else:
                # All retries failed to get valid voltage — use cached values
                if pv2 and pv2.get("pv2_charging_power", 0) > 0:
                    pv2["pv2_input_voltage"] = self._last_pv2_voltage
                    if self._last_pv2_voltage > 0:
                        pv2["pv2_input_current"] = round(
                            pv2["pv2_charging_power"] / self._last_pv2_voltage, 1
                        )
            if pv2:
                metrics.update(pv2)
        except Exception:
            pass
        metrics.update(rated_information)
        # Derived metrics computed here so pv2 data is already merged in.
        add_derived_metrics(metrics)
        warnings = self.read_warnings()
        mode = parse_mode(self.protocol.send_command("QMOD"))
        return build_snapshot(metrics=metrics, static_info=static_info, warnings=warnings, mode=mode)

    def execute_command(self, request: CommandRequest) -> str:
        return self.protocol.send_command(request.command)
