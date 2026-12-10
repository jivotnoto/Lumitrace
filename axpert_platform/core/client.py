from __future__ import annotations

import logging
import threading
from dataclasses import replace
from time import monotonic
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

    STATUS_REFRESH_SECONDS = 5.0
    SETTINGS_REFRESH_SECONDS = 30.0
    UNSUPPORTED_PV2_RETRY_SECONDS = 300.0

    def __init__(self, protocol: AxpertProtocol | None = None):
        self.protocol = protocol or AxpertProtocol()
        self._lock = threading.RLock()
        self._static_info: InverterStaticInfo | None = None
        self._rated_read_at: float | None = None
        self._warnings_read_at: float | None = None
        self._mode_read_at: float | None = None
        self._warnings = ""
        self._mode: str | None = None
        self._last_pv2_voltage: float = 0.0
        self._pv2_supported = False
        self._pv2_retry_at = 0.0

    def connect(self) -> bool:
        with self._lock:
            self._read_mode()
            return True

    def read_static_info(self) -> InverterStaticInfo:
        with self._lock:
            if self._static_info is not None:
                return self._static_info
            firmware_version = normalize_firmware(self.protocol.send_command("QVFW"))
            model_id = self.protocol.send_command("QGMN")
            rated_information = self.read_rated_information()
            self._static_info = InverterStaticInfo(
                firmware_version=firmware_version,
                model_id=model_id,
                model_name=normalize_model_name(model_id),
                rated_information=rated_information,
            )
            return self._static_info

    def read_rated_information(self) -> dict[str, Any]:
        """Always read fresh QPIRI (no cache) to get current inverter settings."""
        with self._lock:
            rated = parse_rated_information(self.protocol.send_command("QPIRI"))
            self._rated_read_at = monotonic()
            if self._static_info is not None:
                self._static_info = replace(self._static_info, rated_information=dict(rated))
            return rated

    def read_warnings(self) -> str:
        with self._lock:
            self._warnings = normalize_warnings(self.protocol.send_command("QPIWS"))
            self._warnings_read_at = monotonic()
            return self._warnings

    def _read_mode(self) -> None:
        self._mode = parse_mode(self.protocol.send_command("QMOD"))
        self._mode_read_at = monotonic()

    def _refresh_background_information(self) -> None:
        reads = (
            (self._warnings_read_at, self.STATUS_REFRESH_SECONDS, self.read_warnings),
            (self._mode_read_at, self.STATUS_REFRESH_SECONDS, self._read_mode),
            (self._rated_read_at, self.SETTINGS_REFRESH_SECONDS, self.read_rated_information),
        )
        missing = [read for last_read, _, read in reads if last_read is None]
        if missing:
            for read in missing:
                read()
            return
        # At most one due auxiliary query per normal cycle, oldest deadline first.
        now = monotonic()
        due = [(last_read + interval, read) for last_read, interval, read in reads
               if now - last_read >= interval]
        if due:
            # Slow configured intervals/reconnects must not stretch cached
            # warnings over several polls just to keep the fast-cycle budget.
            catch_up = any(now - last_read >= interval * 2 for last_read, interval, _ in reads)
            scheduled = sorted(due, key=lambda item: item[0]) if catch_up else [min(due, key=lambda item: item[0])]
            for _, read in scheduled:
                read()

    def _read_pv2(self) -> dict[str, Any]:
        if monotonic() < self._pv2_retry_at:
            return {}
        try:
            pv2 = parse_pv_string2_status(self.protocol.send_command("QPIGS2"))
            if not pv2:
                raise RuntimeError("QPIGS2 returned no PV2 fields")
        except RuntimeError as exc:
            if self._pv2_supported or not ("(NAK)" in str(exc) or "no PV2 fields" in str(exc)):
                # Failed telemetry must not look like zero PV and inflate grid
                # energy. Only a rejected/unsupported optional probe is skipped.
                raise
            self._pv2_retry_at = monotonic() + self.UNSUPPORTED_PV2_RETRY_SECONDS
            _LOGGER.debug("PV2 query unavailable; delaying optional probe", exc_info=True)
            return {}
        self._pv2_supported = True
        voltage = pv2.get("pv2_input_voltage", 0)
        if voltage > 0 or pv2.get("pv2_charging_power", 0) == 0:
            self._last_pv2_voltage = voltage
        elif self._last_pv2_voltage > 0:
            # Legacy two-field replies contain fresh power but omit voltage.
            pv2["pv2_input_voltage"] = self._last_pv2_voltage
            pv2["pv2_input_current"] = round(pv2["pv2_charging_power"] / self._last_pv2_voltage, 1)
        return pv2

    def read_snapshot(self) -> InverterSnapshot:
        with self._lock:
            self.read_static_info()
            self._refresh_background_information()
            # Read both live strings together, after slower settings/status work.
            metrics = parse_general_status(self.protocol.send_command("QPIGS"))
            metrics.update(self._read_pv2())
            metrics.update(self._static_info.rated_information)
            add_derived_metrics(metrics)
            return build_snapshot(metrics=metrics, static_info=self._static_info,
                                  warnings=self._warnings, mode=self._mode)

    def execute_command(self, request: CommandRequest) -> str:
        with self._lock:
            try:
                return self.protocol.send_command(request.command)
            finally:
                # ACK alone is not verification; even a failed write may have
                # reached the inverter. Never reuse pre-command settings/mode.
                if not request.command.startswith("Q"):
                    self._rated_read_at = None
                    self._mode_read_at = None
