from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import CommandRequest, InverterAlertState, InverterSnapshot, InverterStaticInfo

try:
    from pymodbus.client import ModbusSerialClient, ModbusTcpClient
except Exception:  # pragma: no cover
    ModbusSerialClient = None
    ModbusTcpClient = None


@dataclass(slots=True)
class RegisterDef:
    name: str
    address: int
    scale: float = 1.0
    signed: bool = False


def _decode_u16(raw: int, *, signed: bool) -> int:
    if not signed:
        return raw
    return raw - 65536 if raw >= 32768 else raw


def _safe_scale(raw: int, scale: float) -> float:
    value = float(raw)
    if scale != 1.0:
        value *= scale
    return round(value, 3)


class BaseModbusInverterClient:
    def __init__(
        self,
        *,
        model_name: str,
        source: str,
        slave_id: int,
        timeout_seconds: float,
        max_register_batch: int,
    ):
        self.model_name = model_name
        self.source = source
        self.slave_id = int(slave_id)
        self.timeout_seconds = float(timeout_seconds)
        self.max_register_batch = int(max_register_batch)
        self._static_info = InverterStaticInfo(model_name=model_name, model_id=model_name)
        self._last_warnings = ""

    def connect(self) -> bool:
        self.read_snapshot()
        return True

    def read_static_info(self) -> InverterStaticInfo:
        return self._static_info

    def read_rated_information(self) -> dict[str, Any]:
        return {}

    def read_warnings(self) -> str:
        return self._last_warnings

    def execute_command(self, request: CommandRequest) -> str:
        raise RuntimeError(f"Write commands are not implemented yet for model '{self.model_name}'")

    def _read_holding_registers(self, address: int, count: int) -> list[int]:
        raise NotImplementedError

    def _invoke_read_holding_registers(self, client: Any, address: int, count: int) -> Any:
        call_specs = (
            {"address": address, "count": count, "device_id": self.slave_id},
            {"address": address, "count": count, "slave": self.slave_id},
            {"address": address, "count": count, "unit": self.slave_id},
        )
        last_error: Exception | None = None
        for kwargs in call_specs:
            try:
                return client.read_holding_registers(**kwargs)
            except TypeError as exc:
                last_error = exc
                continue
        if last_error is not None:
            raise last_error
        raise RuntimeError("Unsupported pymodbus read_holding_registers signature")

    def _register_map(self) -> list[RegisterDef]:
        raise NotImplementedError

    def _warning_registers(self) -> tuple[int, int] | None:
        return None

    def read_snapshot(self) -> InverterSnapshot:
        register_map = self._register_map()
        metrics: dict[str, Any] = {}

        for item in register_map:
            values = self._read_holding_registers(item.address, 1)
            if not values:
                continue
            decoded = _decode_u16(values[0], signed=item.signed)
            metrics[item.name] = _safe_scale(decoded, item.scale)

        warning_spec = self._warning_registers()
        if warning_spec is not None:
            warn_addr, warn_count = warning_spec
            warning_regs = self._read_holding_registers(warn_addr, warn_count)
            if warning_regs:
                self._last_warnings = "".join(f"{value:016b}" for value in warning_regs)

        if not metrics:
            raise RuntimeError(f"No Modbus registers read for model '{self.model_name}'")

        # Derived compatibility aliases used by existing dashboards and aggregations.
        if "ac_output_active_power" in metrics and "load_power" not in metrics:
            metrics["load_power"] = metrics["ac_output_active_power"]
        if "pv_total_power" in metrics and "pv_charging_power" not in metrics:
            metrics["pv_charging_power"] = metrics["pv_total_power"]

        return InverterSnapshot(
            metrics=metrics,
            alerts=InverterAlertState(warnings=self._last_warnings, mode=None, status_binary=None),
            static_info=self._static_info,
            source=self.source,
        )


class ModbusRTUInverterClient(BaseModbusInverterClient):
    def __init__(
        self,
        *,
        serial_port: str,
        baud_rate: int,
        model_name: str,
        slave_id: int,
        timeout_seconds: float,
        max_register_batch: int,
    ):
        super().__init__(
            model_name=model_name,
            source="rs485",
            slave_id=slave_id,
            timeout_seconds=timeout_seconds,
            max_register_batch=max_register_batch,
        )
        self.serial_port = serial_port
        self.baud_rate = int(baud_rate)

    def _read_holding_registers(self, address: int, count: int) -> list[int]:
        if ModbusSerialClient is None:
            raise RuntimeError("pymodbus is not installed; install pymodbus and pyserial to use RS485 mode")

        client = ModbusSerialClient(
            port=self.serial_port,
            baudrate=self.baud_rate,
            bytesize=8,
            parity="N",
            stopbits=1,
            timeout=self.timeout_seconds,
        )
        try:
            if not client.connect():
                raise RuntimeError(f"Could not open RS485 port {self.serial_port}")
            result = self._invoke_read_holding_registers(client, address, count)
            if getattr(result, "isError", lambda: True)():
                raise RuntimeError(f"Modbus RTU read failed at address {address}")
            return list(getattr(result, "registers", []) or [])
        finally:
            client.close()

    def _register_map(self) -> list[RegisterDef]:
        easun_smg_ii = [
            RegisterDef("inverter_mode", 201, scale=1.0, signed=False),
            RegisterDef("grid_voltage", 202, scale=0.1),
            RegisterDef("grid_frequency", 203, scale=0.01),
            RegisterDef("grid_power", 204, scale=1.0, signed=True),
            RegisterDef("ac_output_active_power", 254, scale=1.0),
            RegisterDef("output_load_percent", 256, scale=1.0),
            RegisterDef("battery_voltage", 277, scale=0.1),
            RegisterDef("battery_current", 278, scale=0.1, signed=True),
            RegisterDef("battery_power", 279, scale=1.0, signed=True),
            RegisterDef("battery_capacity", 280, scale=1.0),
            RegisterDef("pv_total_power", 302, scale=1.0),
        ]
        growatt_mod_v124 = [
            RegisterDef("pv1_voltage", 0, scale=0.1),
            RegisterDef("pv1_current", 1, scale=0.1),
            RegisterDef("pv_total_power", 2, scale=1.0),
            RegisterDef("grid_voltage", 11, scale=0.1),
            RegisterDef("grid_frequency", 12, scale=0.01),
            RegisterDef("ac_output_active_power", 13, scale=1.0),
            RegisterDef("battery_voltage", 21, scale=0.1),
            RegisterDef("battery_current", 22, scale=0.1, signed=True),
            RegisterDef("battery_capacity", 23, scale=1.0),
            RegisterDef("inverter_temperature", 31, scale=0.1),
        ]
        maps = {
            "easun_smg_ii": easun_smg_ii,
            "easun_smx_ii": easun_smg_ii,
            "srne_hf": easun_smg_ii,
            "growatt_mod_v124": growatt_mod_v124,
        }
        return maps.get(self.model_name, easun_smg_ii)

    def _warning_registers(self) -> tuple[int, int] | None:
        return (104, 2)


class DeyeTCPInverterClient(BaseModbusInverterClient):
    def __init__(
        self,
        *,
        host: str,
        port: int,
        protocol_mode: str,
        model_name: str,
        slave_id: int,
        timeout_seconds: float,
        max_register_batch: int,
    ):
        super().__init__(
            model_name=model_name,
            source="tcp",
            slave_id=slave_id,
            timeout_seconds=timeout_seconds,
            max_register_batch=max_register_batch,
        )
        self.host = host
        self.port = int(port)
        self.protocol_mode = protocol_mode

    def _read_holding_registers(self, address: int, count: int) -> list[int]:
        if ModbusTcpClient is None:
            raise RuntimeError("pymodbus is not installed; install pymodbus to use Deye TCP mode")

        if self.protocol_mode == "proprietary":
            raise RuntimeError(
                "Deye proprietary framing mode is not yet implemented in this build; use tcp_protocol=standard or auto for standard-compatible loggers"
            )

        client = ModbusTcpClient(host=self.host, port=self.port, timeout=self.timeout_seconds)
        try:
            if not client.connect():
                raise RuntimeError(f"Could not connect to Deye device at {self.host}:{self.port}")
            result = self._invoke_read_holding_registers(client, address, count)
            if getattr(result, "isError", lambda: True)():
                raise RuntimeError(f"Deye TCP read failed at address {address}")
            return list(getattr(result, "registers", []) or [])
        except Exception as exc:
            if self.protocol_mode == "auto" and self.port == 8899:
                raise RuntimeError(
                    f"Deye read failed on {self.host}:{self.port} using standard Modbus TCP. Logger may require proprietary framing. Original error: {exc}"
                ) from exc
            raise
        finally:
            client.close()

    def _register_map(self) -> list[RegisterDef]:
        sg04lp3 = [
            RegisterDef("running_state", 500, scale=1.0),
            RegisterDef("battery_voltage", 587, scale=0.01),
            RegisterDef("battery_capacity", 588, scale=1.0),
            RegisterDef("battery_power", 590, scale=1.0, signed=True),
            RegisterDef("battery_current", 591, scale=0.01, signed=True),
            RegisterDef("grid_voltage_l1", 598, scale=0.1),
            RegisterDef("grid_voltage_l2", 599, scale=0.1),
            RegisterDef("grid_voltage_l3", 600, scale=0.1),
            RegisterDef("grid_power", 625, scale=1.0, signed=True),
            RegisterDef("pv1_power", 672, scale=1.0),
            RegisterDef("pv2_power", 673, scale=1.0),
            RegisterDef("pv_total_power", 672, scale=1.0),
        ]
        sg03lp1 = [
            RegisterDef("running_state", 500, scale=1.0),
            RegisterDef("battery_voltage", 183, scale=0.01),
            RegisterDef("battery_capacity", 184, scale=1.0),
            RegisterDef("battery_power", 190, scale=1.0, signed=True),
            RegisterDef("battery_current", 191, scale=0.01, signed=True),
            RegisterDef("grid_voltage", 150, scale=0.1),
            RegisterDef("grid_power", 169, scale=1.0, signed=True),
            RegisterDef("pv1_power", 186, scale=1.0),
            RegisterDef("pv2_power", 187, scale=1.0),
            RegisterDef("pv_total_power", 186, scale=1.0),
        ]
        maps = {
            "deye_sg04lp3": sg04lp3,
            "deye_sg03lp1": sg03lp1,
            "deye_generic": sg04lp3,
        }
        return maps.get(self.model_name, sg04lp3)

    def _warning_registers(self) -> tuple[int, int] | None:
        return (103, 4)
