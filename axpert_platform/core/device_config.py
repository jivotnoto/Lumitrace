from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any


SUPPORTED_DRIVERS = {"axpert_usb", "axpert_rs232", "axpert_rs485", "modbus_rtu", "deye_tcp"}
SUPPORTED_TCP_PROTOCOLS = {"auto", "standard", "proprietary"}

SUPPORTED_MODELS_BY_DRIVER: dict[str, list[str]] = {
    "axpert_usb": ["axpert_axpert_usb"],
    "axpert_rs232": ["axpert_pi30_rs232"],
    "axpert_rs485": ["axpert_pi30_rs485", "axpert_pi18_rs485"],
    "modbus_rtu": [
        "easun_smg_ii",
        "easun_smx_ii",
        "srne_hf",
        "growatt_mod_v124",
    ],
    "deye_tcp": [
        "deye_sg04lp3",
        "deye_sg03lp1",
        "deye_generic",
    ],
}

MODEL_DEFAULTS: dict[str, dict[str, Any]] = {
    "axpert_axpert_usb": {"baud_rate": 9600},
    "axpert_pi30_rs232": {"baud_rate": 2400},
    "axpert_pi30_rs485": {"baud_rate": 2400},
    "axpert_pi18_rs485": {"baud_rate": 2400},
    "easun_smg_ii": {"baud_rate": 9600},
    "easun_smx_ii": {"baud_rate": 9600},
    "srne_hf": {"baud_rate": 9600},
    "growatt_mod_v124": {"baud_rate": 9600},
    "deye_sg04lp3": {"tcp_port": 8899, "tcp_protocol": "auto"},
    "deye_sg03lp1": {"tcp_port": 8899, "tcp_protocol": "auto"},
    "deye_generic": {"tcp_port": 8899, "tcp_protocol": "auto"},
}


@dataclass(slots=True)
class InverterDeviceConfig:
    driver: str = "axpert_usb"
    model: str = "axpert_axpert_usb"
    source: str = "usb"
    serial_port: str = "/dev/ttyUSB0"
    baud_rate: int = 9600
    slave_id: int = 1
    tcp_host: str = "127.0.0.1"
    tcp_port: int = 8899
    tcp_protocol: str = "auto"
    timeout_seconds: float = 3.0
    max_register_batch: int = 32

    def normalized(self) -> "InverterDeviceConfig":
        driver = str(self.driver or "axpert_usb").strip().lower()
        if driver not in SUPPORTED_DRIVERS:
            driver = "axpert_usb"

        raw_model = str(self.model or "").strip()
        if not raw_model or (raw_model == "axpert_axpert_usb" and driver != "axpert_usb"):
            model = self.default_model_for_driver(driver)
        else:
            model = raw_model
        source = str(self.source or "").strip().lower() or self.default_source_for_driver(driver)
        serial_port = str(self.serial_port or "/dev/ttyUSB0").strip() or "/dev/ttyUSB0"
        tcp_host = str(self.tcp_host or "127.0.0.1").strip() or "127.0.0.1"
        tcp_protocol = str(self.tcp_protocol or "auto").strip().lower()
        if tcp_protocol not in SUPPORTED_TCP_PROTOCOLS:
            tcp_protocol = "auto"

        baud_rate = int(self.baud_rate or 9600)
        if baud_rate <= 0:
            baud_rate = 9600

        slave_id = int(self.slave_id or 1)
        if slave_id < 1 or slave_id > 247:
            slave_id = 1

        tcp_port = int(self.tcp_port or 8899)
        if tcp_port < 1 or tcp_port > 65535:
            tcp_port = 8899

        timeout_seconds = float(self.timeout_seconds or 3.0)
        if timeout_seconds <= 0:
            timeout_seconds = 3.0

        max_register_batch = int(self.max_register_batch or 32)
        if max_register_batch < 1:
            max_register_batch = 1
        if max_register_batch > 256:
            max_register_batch = 256

        return InverterDeviceConfig(
            driver=driver,
            model=model,
            source=source,
            serial_port=serial_port,
            baud_rate=baud_rate,
            slave_id=slave_id,
            tcp_host=tcp_host,
            tcp_port=tcp_port,
            tcp_protocol=tcp_protocol,
            timeout_seconds=timeout_seconds,
            max_register_batch=max_register_batch,
        )

    @staticmethod
    def default_model_for_driver(driver: str) -> str:
        if driver == "axpert_rs232":
            return "axpert_pi30_rs232"
        if driver == "axpert_rs485":
            return "axpert_pi30_rs485"
        if driver == "modbus_rtu":
            return "easun_smg_ii"
        if driver == "deye_tcp":
            return "deye_sg04lp3"
        return "axpert_axpert_usb"

    @staticmethod
    def default_source_for_driver(driver: str) -> str:
        if driver == "axpert_rs232":
            return "rs232"
        if driver == "axpert_rs485":
            return "rs485"
        if driver == "modbus_rtu":
            return "rs485"
        if driver == "deye_tcp":
            return "tcp"
        return "usb"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_DEVICE_CONFIG = InverterDeviceConfig()


def load_device_config(raw: str | dict[str, Any] | None) -> InverterDeviceConfig:
    if raw is None:
        return DEFAULT_DEVICE_CONFIG.normalized()

    payload: dict[str, Any]
    if isinstance(raw, dict):
        payload = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return DEFAULT_DEVICE_CONFIG.normalized()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return DEFAULT_DEVICE_CONFIG.normalized()
        if not isinstance(parsed, dict):
            return DEFAULT_DEVICE_CONFIG.normalized()
        payload = parsed
    else:
        return DEFAULT_DEVICE_CONFIG.normalized()

    return InverterDeviceConfig(
        driver=str(payload.get("driver", DEFAULT_DEVICE_CONFIG.driver)),
        model=str(payload.get("model", DEFAULT_DEVICE_CONFIG.model)),
        source=str(payload.get("source", DEFAULT_DEVICE_CONFIG.source)),
        serial_port=str(payload.get("serial_port", DEFAULT_DEVICE_CONFIG.serial_port)),
        baud_rate=int(payload.get("baud_rate", DEFAULT_DEVICE_CONFIG.baud_rate)),
        slave_id=int(payload.get("slave_id", DEFAULT_DEVICE_CONFIG.slave_id)),
        tcp_host=str(payload.get("tcp_host", DEFAULT_DEVICE_CONFIG.tcp_host)),
        tcp_port=int(payload.get("tcp_port", DEFAULT_DEVICE_CONFIG.tcp_port)),
        tcp_protocol=str(payload.get("tcp_protocol", DEFAULT_DEVICE_CONFIG.tcp_protocol)),
        timeout_seconds=float(payload.get("timeout_seconds", DEFAULT_DEVICE_CONFIG.timeout_seconds)),
        max_register_batch=int(payload.get("max_register_batch", DEFAULT_DEVICE_CONFIG.max_register_batch)),
    ).normalized()


def device_capabilities() -> dict[str, Any]:
    return {
        "drivers": sorted(SUPPORTED_DRIVERS),
        "models_by_driver": SUPPORTED_MODELS_BY_DRIVER,
        "model_defaults": MODEL_DEFAULTS,
        "tcp_protocols": sorted(SUPPORTED_TCP_PROTOCOLS),
    }
