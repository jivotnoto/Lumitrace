from __future__ import annotations

from .models import CommandRequest, InverterSnapshot, InverterStaticInfo
from .parser import (
    build_snapshot,
    normalize_firmware,
    normalize_model_name,
    normalize_warnings,
    parse_general_status,
    parse_mode,
    parse_rated_information,
)
from .protocol import AxpertProtocol


class AxpertClient:
    """High-level inverter client backed by the reusable protocol layer."""

    def __init__(self, protocol: AxpertProtocol | None = None):
        self.protocol = protocol or AxpertProtocol()
        self._static_info: InverterStaticInfo | None = None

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

    def read_warnings(self) -> str:
        return normalize_warnings(self.protocol.send_command("QPIWS"))

    def read_snapshot(self) -> InverterSnapshot:
        static_info = self.read_static_info()
        metrics = parse_general_status(self.protocol.send_command("QPIGS"))
        metrics.update(static_info.rated_information)
        warnings = self.read_warnings()
        mode = parse_mode(self.protocol.send_command("QMOD"))
        return build_snapshot(metrics=metrics, static_info=static_info, warnings=warnings, mode=mode)

    def execute_command(self, request: CommandRequest) -> str:
        return self.protocol.send_command(request.command)
