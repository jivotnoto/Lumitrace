from __future__ import annotations

from typing import Any

from .client import AxpertClient
from .device_config import InverterDeviceConfig
from .modbus_clients import DeyeTCPInverterClient, ModbusRTUInverterClient
from .protocol import AxpertProtocol, SerialConnection


def create_inverter_client(config: InverterDeviceConfig) -> Any:
    normalized = config.normalized()

    if normalized.driver == "modbus_rtu":
        return ModbusRTUInverterClient(
            serial_port=normalized.serial_port,
            baud_rate=normalized.baud_rate,
            model_name=normalized.model,
            slave_id=normalized.slave_id,
            timeout_seconds=normalized.timeout_seconds,
            max_register_batch=normalized.max_register_batch,
        )

    if normalized.driver in {"axpert_rs232", "axpert_rs485"}:
        transport_factory = lambda timeout=5000: SerialConnection(
            port=normalized.serial_port,
            baudrate=normalized.baud_rate,
            timeout=timeout,
        )
        return AxpertClient(protocol=AxpertProtocol(transport_factory=transport_factory))

    if normalized.driver == "deye_tcp":
        return DeyeTCPInverterClient(
            host=normalized.tcp_host,
            port=normalized.tcp_port,
            protocol_mode=normalized.tcp_protocol,
            model_name=normalized.model,
            slave_id=normalized.slave_id,
            timeout_seconds=normalized.timeout_seconds,
            max_register_batch=normalized.max_register_batch,
        )

    return AxpertClient()
