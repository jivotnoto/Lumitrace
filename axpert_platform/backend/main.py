from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import sqlite3
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote
try:
    from bleak import BleakScanner
except Exception:
    BleakScanner = None

import httpx
from fastapi import (
    Body,
    Cookie,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from axpert_platform.core import AxpertClient, CommandRequest
from axpert_platform.core.models import utc_now

from .automation import NightTariffAutomationService
from .auth import Principal, hash_secret, verify_secret
from .bms_ble import BmsBluetoothService
from .config import settings
from .db import Database
from .mqtt import MqttPublisher
from .poller import PollingService
from .license import LicenseManager
from .metrics import AppMetrics, CONTENT_TYPE_LATEST
from .tls import TlsManager


_LOGGER = logging.getLogger(__name__)


ROLE_ORDER = {"guest": 0, "viewer": 1, "operator": 2, "admin": 3}
HOP_BY_HOP_HEADERS = {
    "connection",
    "content-encoding",
    "content-length",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
DEFAULT_BATTERY_PROFILE = {
    "profile_name": "Main battery bank",
    "chemistry": "LiFePO4",
    "battery_model": "51.2V 300Ah 15.36kWh",
    "total_ah": 300,
    "cell_count": 16,
    "nominal_cell_voltage": 3.2,
    "working_voltage_min_pack": 43.2,
    "working_voltage_max_pack": 57.6,
    "top_balance_cell_voltage": 3.45,
    "top_balance_enabled": False,
    "float_voltage_pack": 53.4,
    "absorb_voltage_pack": 53.8,
    "low_cutoff_pack": 48.0,
    "back_to_grid_voltage": 50.0,
    "back_to_discharge_voltage": 53.0,
    "rated_charge_discharge_current": 150,
    "max_charge_current": 150,
    "max_discharge_current": 150,
    "daily_profile_enabled": True,
    "daily_max_dod_percent": 80,
    "daily_reserve_soc_percent": 20,
    "daily_target_max_soc_percent": 100,
    "notes": "",
}
BATTTERY_PRESET_DEFINITIONS = {
    "standard_80_dod": {
        "preset_id": "standard_80_dod",
        "profile_name": "Standard Daily 80% DoD",
        "battery_model": "51.2V 300Ah 15.36kWh",
        "top_balance_enabled": False,
        "float_voltage_pack": 53.4,
        "absorb_voltage_pack": 53.8,
        "low_cutoff_pack": 48.0,
        "back_to_grid_voltage": 50.0,
        "back_to_discharge_voltage": 53.0,
        "daily_profile_enabled": True,
        "daily_max_dod_percent": 80,
        "daily_reserve_soc_percent": 20,
        "daily_target_max_soc_percent": 100,
        "notes": "Daily life-preserving operating profile.",
    },
    "top_balance": {
        "preset_id": "top_balance",
        "profile_name": "Top Balance Profile",
        "battery_model": "51.2V 300Ah 15.36kWh",
        "top_balance_enabled": True,
        "top_balance_cell_voltage": 3.45,
        "float_voltage_pack": 55.2,
        "absorb_voltage_pack": 55.2,
        "low_cutoff_pack": 48.0,
        "daily_profile_enabled": False,
        "daily_max_dod_percent": 20,
        "daily_reserve_soc_percent": 80,
        "daily_target_max_soc_percent": 100,
        "notes": "Commissioning profile for supervised top balancing. Not intended for normal daily cycling.",
    },
}
DEFAULT_BMS_CONFIG = {
    "enabled": False,
    "transport": "can",
    "interface_name": "can0",
    "baud_rate": 500000,
    "protocol": "easun_external_can_500k",
    "bluetooth_adapter": "hci0",
    "bluetooth_address": "",
    "bluetooth_name": "",
    "battery_nodes": 1,
    "device_label": "Battery BMS",
    "poll_interval_seconds": 2,
    "status": "not_configured",
    "notes": "",
}

BMS_PROTOCOL_OPTIONS = [
    {
        "id": "easun_external_can_500k",
        "label": "EASUN External CAN (500 kbps)",
        "transport": "can",
        "baud_rate": 500000,
        "description": "Battery CAN port for inverter summary battery information at 500 kbps.",
    },
    {
        "id": "easun_external_rs485_9600",
        "label": "EASUN External RS485 (9600 bps)",
        "transport": "rs485",
        "baud_rate": 9600,
        "description": "Battery external RS485 port for inverter summary battery information at 9600 bps.",
    },
    {
        "id": "easun_upper_computer_port",
        "label": "Upper Computer Service Port",
        "transport": "service",
        "baud_rate": 0,
        "description": "Computer service/maintenance communication port described in the battery manual.",
    },
    {
        "id": "easun_parallel_rs485_bus",
        "label": "Parallel Battery RS485 Bus",
        "transport": "rs485",
        "baud_rate": 9600,
        "description": "Parallel pack RS485 communication bus with address compatibility support.",
    },
    {
        "id": "jbd_ble_generic",
        "label": "JBD BLE (generic)",
        "transport": "bluetooth",
        "baud_rate": 0,
        "description": "Bluetooth LE transport for JBD-style battery modules (host-side Linux adapter).",
    },
]


def _percentage_setting_options(
    _label_prefix: str,
    command_name: str,
    command_prefix: str,
    min_value: int,
    max_value: int,
    step: int = 5,
) -> list[dict[str, str]]:
    return [
        {
            "label": f"{value}%",
            "value": str(value),
            "command_name": command_name,
            "command": f"{command_prefix}{value:03d}",
        }
        for value in range(min_value, max_value + 1, step)
    ]


WRITE_COMMANDS = {
    "set_ac_input_range": ["PGR00", "PGR01"],
    "set_output_source_priority": ["POP00", "POP01", "POP02"],
    "set_charger_source_priority": ["PCP00", "PCP01", "PCP02", "PCP03"],
    "set_battery_type": ["PBT00", "PBT01", "PBT02", "PBT03", "PBT04", "PBT05", "PBT06", "PBT07", "PBT08"],
    "set_output_voltage": ["POPV220", "POPV230", "POPV240"],
    "set_output_frequency": ["POPF50", "POPF60"],
    # Enable/disable flag toggle commands (PE=enable, PD=disable)
    "toggle_buzzer": ["PEa", "PDa"],
    "toggle_overload_bypass": ["PEb", "PDb"],
    "toggle_fault_code_record": ["PEd", "PDd"],
    "toggle_power_saving": ["PEj", "PDj"],
    "toggle_lcd_auto_return": ["PEk", "PDk"],
    "toggle_alarm_primary_source": ["PEl", "PDl"],
    "toggle_overload_fault": ["PEn", "PDn"],
    "toggle_overload_restart": ["PEu", "PDu"],
    "toggle_over_temp_restart": ["PEv", "PDv"],
    "toggle_backlight": ["PEx", "PDx"],
    "toggle_beeps_primary_interrupt": ["PEy", "PDy"],
    "toggle_overload_bypass_utility": ["PEz", "PDz"],
    # Battery equalization
    "set_battery_equalization": ["PBEQE", "PBEQD"],
    "set_battery_equalization_realtime": ["PBEQRE", "PBEQRD"],
    # Lithium/BMS percentage thresholds
    "set_back_to_grid_capacity": [item["command"] for item in _percentage_setting_options("Back to grid", "set_back_to_grid_capacity", "PBCC", 5, 95)],
    "set_back_to_discharge_capacity": [item["command"] for item in _percentage_setting_options("Back to discharge", "set_back_to_discharge_capacity", "PBDC", 10, 100)],
    "set_battery_cutoff_capacity": [item["command"] for item in _percentage_setting_options("Battery cut-off", "set_battery_cutoff_capacity", "PSDC", 0, 90)],
    # Restore factory defaults
    "restore_factory_defaults": ["PF"],
}

# Numeric write commands: prefix + formatted value
NUMERIC_WRITE_COMMANDS: dict[str, dict[str, Any]] = {
    "set_battery_bulk_voltage": {"prefix": "PCVV", "min": 42.0, "max": 58.4, "step": 0.1, "format": "{:04.1f}", "unit": "V"},
    "set_battery_float_voltage": {"prefix": "PBFT", "min": 42.0, "max": 58.4, "step": 0.1, "format": "{:04.1f}", "unit": "V"},
    "set_battery_cutoff_voltage": {"prefix": "PSDV", "min": 40.0, "max": 54.0, "step": 0.1, "format": "{:04.1f}", "unit": "V"},
    "set_max_charging_current": {"prefix": "MNCHGC", "min": 0, "max": 150, "step": 10, "format": "{:03d}", "unit": "A"},
    "set_max_utility_charging_current": {"prefix": "MUCHGC", "min": 2, "max": 150, "step": 10, "format": "0{:03d}", "unit": "A"},
    "set_max_ac_charging_current": {"prefix": "MUCHGC", "min": 2, "max": 150, "step": 10, "format": "0{:03d}", "unit": "A"},
    "set_back_to_grid_voltage": {"prefix": "PBCV", "min": 42.0, "max": 58.0, "step": 0.1, "format": "{:04.1f}", "unit": "V"},
    "set_back_to_discharge_voltage": {"prefix": "PBDV", "min": 42.0, "max": 58.0, "step": 0.1, "format": "{:04.1f}", "unit": "V"},
    "set_equalization_voltage": {"prefix": "PBEQV", "min": 48.0, "max": 63.0, "step": 0.1, "format": "{:04.1f}", "unit": "V"},
    "set_equalization_time": {"prefix": "PBEQT", "min": 5, "max": 900, "step": 5, "format": "{:03d}", "unit": "min"},
    "set_equalization_timeout": {"prefix": "PBEQOT", "min": 5, "max": 900, "step": 5, "format": "{:03d}", "unit": "min"},
    "set_equalization_period": {"prefix": "PBEQP", "min": 1, "max": 900, "step": 1, "format": "{:03d}", "unit": "days"},
    "set_equalization_max_current": {"prefix": "PBEQMC", "min": 0, "max": 150, "step": 10, "format": "{:03d}", "unit": "A"},
}

# Enable/disable flag metadata for UI rendering
FLAG_DEFINITIONS: dict[str, dict[str, str]] = {
    "a": {"label": "Buzzer", "command_name": "toggle_buzzer"},
    "b": {"label": "Overload bypass to utility", "command_name": "toggle_overload_bypass"},
    "d": {"label": "Fault code record", "command_name": "toggle_fault_code_record"},
    "j": {"label": "Power saving", "command_name": "toggle_power_saving"},
    "k": {"label": "LCD auto-return to main screen", "command_name": "toggle_lcd_auto_return"},
    "l": {"label": "Alarm on primary source interrupt", "command_name": "toggle_alarm_primary_source"},
    "n": {"label": "Overload fault", "command_name": "toggle_overload_fault"},
    "u": {"label": "Overload auto restart", "command_name": "toggle_overload_restart"},
    "v": {"label": "Over temperature auto restart", "command_name": "toggle_over_temp_restart"},
    "x": {"label": "Backlight", "command_name": "toggle_backlight"},
    "y": {"label": "Beeps while primary source interrupt", "command_name": "toggle_beeps_primary_interrupt"},
    "z": {"label": "Bypass function", "command_name": "toggle_overload_bypass_utility"},
}

COMMAND_PRESETS = [
    {"group": "AC Input Range", "label": "Appliance / Generator friendly", "command_name": "set_ac_input_range", "command": "PGR00"},
    {"group": "AC Input Range", "label": "UPS / Tight grid range", "command_name": "set_ac_input_range", "command": "PGR01"},
    {"group": "Output Priority", "label": "Utility Solar Battery", "command_name": "set_output_source_priority", "command": "POP00"},
    {"group": "Output Priority", "label": "Solar Utility Battery", "command_name": "set_output_source_priority", "command": "POP01"},
    {"group": "Output Priority", "label": "Solar Battery Utility", "command_name": "set_output_source_priority", "command": "POP02"},
    {"group": "Charger Priority", "label": "Utility first", "command_name": "set_charger_source_priority", "command": "PCP00"},
    {"group": "Charger Priority", "label": "Solar first", "command_name": "set_charger_source_priority", "command": "PCP01"},
    {"group": "Charger Priority", "label": "Solar + Utility", "command_name": "set_charger_source_priority", "command": "PCP02"},
    {"group": "Charger Priority", "label": "Solar only", "command_name": "set_charger_source_priority", "command": "PCP03"},
    {"group": "Battery Type", "label": "AGM", "command_name": "set_battery_type", "command": "PBT00"},
    {"group": "Battery Type", "label": "Flooded", "command_name": "set_battery_type", "command": "PBT01"},
    {"group": "Battery Type", "label": "User / Lithium custom", "command_name": "set_battery_type", "command": "PBT02"},
    {"group": "Battery Type", "label": "Pylon", "command_name": "set_battery_type", "command": "PBT03"},
    {"group": "Battery Type", "label": "Weco", "command_name": "set_battery_type", "command": "PBT04"},
    {"group": "Battery Type", "label": "Soltaro", "command_name": "set_battery_type", "command": "PBT05"},
    {"group": "Battery Type", "label": "BAK", "command_name": "set_battery_type", "command": "PBT06"},
    {"group": "Battery Type", "label": "LG Resu", "command_name": "set_battery_type", "command": "PBT07"},
    {"group": "Battery Type", "label": "BYD", "command_name": "set_battery_type", "command": "PBT08"},
]
INVERTER_SETTING_OPTIONS = {
    "output_source_priority": [
        {"label": "Utility Solar Battery", "value": "0", "command_name": "set_output_source_priority", "command": "POP00"},
        {"label": "Solar Utility Battery", "value": "1", "command_name": "set_output_source_priority", "command": "POP01"},
        {"label": "Solar Battery Utility", "value": "2", "command_name": "set_output_source_priority", "command": "POP02"},
    ],
    "ac_input_range": [
        {"label": "Appliance / Generator friendly", "value": "0", "command_name": "set_ac_input_range", "command": "PGR00"},
        {"label": "UPS / Tight grid range", "value": "1", "command_name": "set_ac_input_range", "command": "PGR01"},
    ],
    "output_voltage": [
        {"label": "220 V", "value": "220", "command_name": "set_output_voltage", "command": "POPV220"},
        {"label": "230 V", "value": "230", "command_name": "set_output_voltage", "command": "POPV230"},
        {"label": "240 V", "value": "240", "command_name": "set_output_voltage", "command": "POPV240"},
    ],
    "output_frequency": [
        {"label": "50 Hz", "value": "50", "command_name": "set_output_frequency", "command": "POPF50"},
        {"label": "60 Hz", "value": "60", "command_name": "set_output_frequency", "command": "POPF60"},
    ],
    "battery_type": [
        {"label": "AGM", "value": "0", "command_name": "set_battery_type", "command": "PBT00"},
        {"label": "Flooded", "value": "1", "command_name": "set_battery_type", "command": "PBT01"},
        {"label": "User / Lithium custom", "value": "2", "command_name": "set_battery_type", "command": "PBT02"},
        {"label": "Pylon", "value": "3", "command_name": "set_battery_type", "command": "PBT03"},
        {"label": "Weco", "value": "4", "command_name": "set_battery_type", "command": "PBT04"},
        {"label": "Soltaro", "value": "5", "command_name": "set_battery_type", "command": "PBT05"},
        {"label": "BAK", "value": "6", "command_name": "set_battery_type", "command": "PBT06"},
        {"label": "LG Resu", "value": "7", "command_name": "set_battery_type", "command": "PBT07"},
        {"label": "BYD", "value": "8", "command_name": "set_battery_type", "command": "PBT08"},
    ],
    "charger_source_priority": [
        {"label": "Utility first", "value": "0", "command_name": "set_charger_source_priority", "command": "PCP00"},
        {"label": "Solar first", "value": "1", "command_name": "set_charger_source_priority", "command": "PCP01"},
        {"label": "Solar + Utility", "value": "2", "command_name": "set_charger_source_priority", "command": "PCP02"},
        {"label": "Solar only", "value": "3", "command_name": "set_charger_source_priority", "command": "PCP03"},
    ],
    "battery_equalization": [
        {"label": "Disabled", "value": "0", "command_name": "set_battery_equalization", "command": "PBEQD"},
        {"label": "Enabled", "value": "1", "command_name": "set_battery_equalization", "command": "PBEQE"},
    ],
    "battery_equalization_realtime": [
        {"label": "Disabled", "value": "0", "command_name": "set_battery_equalization_realtime", "command": "PBEQRD"},
        {"label": "Activate now", "value": "1", "command_name": "set_battery_equalization_realtime", "command": "PBEQRE"},
    ],
    "back_to_grid_capacity": _percentage_setting_options("Back to grid", "set_back_to_grid_capacity", "PBCC", 5, 95),
    "back_to_discharge_capacity": _percentage_setting_options("Back to discharge", "set_back_to_discharge_capacity", "PBDC", 10, 100),
    "battery_cutoff_capacity": _percentage_setting_options("Battery cut-off", "set_battery_cutoff_capacity", "PSDC", 0, 90),
}
MQTT_CONFIG_KEY = "mqtt_config"
MOSQUITTO_CONFIG_DIR = settings.data_dir / "mosquitto-config"
MOSQUITTO_PASSWD_PATH = MOSQUITTO_CONFIG_DIR / "passwd"


@dataclass(slots=True)
class AppState:
    db: Database
    poller: PollingService
    bms_ble: BmsBluetoothService
    automation: NightTariffAutomationService
    mqtt: MqttPublisher
    metrics: AppMetrics
    tls: TlsManager
    license: LicenseManager


settings.ensure_directories()
database = Database(settings.db_path)
database.initialize()
database.ensure_default_admin(
    settings.bootstrap_admin_username,
    hash_secret(settings.bootstrap_admin_password),
    hash_secret(settings.bootstrap_admin_pin),
)
mqtt = MqttPublisher(settings, INVERTER_SETTING_OPTIONS)
saved_scan_interval = database.get_setting("scan_interval")
initial_scan_interval = int(saved_scan_interval) if saved_scan_interval and saved_scan_interval.isdigit() else settings.scan_interval
metrics = AppMetrics()
poller = PollingService(AxpertClient(), database, mqtt, metrics, initial_scan_interval)
bms_ble = BmsBluetoothService(database)
automation = NightTariffAutomationService(database, poller)
tls = TlsManager(settings.tls_dir, settings.tls_common_name)
license_mgr = LicenseManager(settings.data_dir)
license_mgr.load()

app = FastAPI(title=settings.app_name)
app.mount("/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")

async def handle_mqtt_command(setting_key: str, selected_value: str) -> dict[str, Any]:
    try:
        command = resolve_inverter_setting_command(setting_key, selected_value)
    except (KeyError, ValueError) as exc:
        database.record_audit_event("mqtt", "mqtt_command_blocked", "failure", {"setting_key": setting_key, "value": selected_value})
        raise ValueError(str(exc)) from exc

    try:
        response = await poller.execute_command(
            CommandRequest(
                command=command["command"],
                payload={"setting_key": setting_key, "selected_value": selected_value, "source": "mqtt"},
                actor="mqtt",
            )
        )
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    return {
        "status": "ok",
        "setting_key": setting_key,
        "selected_value": selected_value,
        "applied_label": command["label"],
        "response": response,
    }


mqtt.set_command_handler(handle_mqtt_command)


@app.on_event("startup")
async def startup() -> None:
    tls.ensure_self_signed()

    startup_mqtt_config = effective_mqtt_config(load_saved_mqtt_config(database))
    mqtt_error: Exception | None = None
    for _ in range(10):
        try:
            mqtt.reconfigure(startup_mqtt_config)
            if mqtt.client is None and mqtt.enabled:
                mqtt.connect()
            mqtt_error = None
            break
        except Exception as exc:
            mqtt_error = exc
            await asyncio.sleep(0.5)
    if mqtt_error is not None:
        _LOGGER.warning("MQTT startup connection failed; continuing without MQTT: %s", mqtt_error)
    await poller.start()
    await bms_ble.start()
    await automation.start()


@app.on_event("shutdown")
async def shutdown() -> None:
    await automation.stop()
    await bms_ble.stop()
    await poller.stop()
    mqtt.disconnect()


def get_state() -> AppState:
    return AppState(db=database, poller=poller, bms_ble=bms_ble, automation=automation, mqtt=mqtt, metrics=metrics, tls=tls, license=license_mgr)


@app.get("/metrics")
async def prometheus_metrics(state: AppState = Depends(get_state)):
    body = state.metrics.render()
    return Response(content=body, media_type=CONTENT_TYPE_LATEST)


def build_proxy_headers(request: Request) -> dict[str, str]:
    return {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in HOP_BY_HOP_HEADERS and key.lower() != "host"
    }


def build_upstream_path(path: str) -> str:
    if not path:
        return "/grafana/"
    return f"/grafana/{quote(path, safe='/:@!$&()*+,;=-._~')}"


def build_proxy_response_headers(upstream: httpx.Response) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, value in upstream.headers.items():
        lower = key.lower()
        if lower in HOP_BY_HOP_HEADERS:
            continue
        if lower == "location":
            value = value.replace(settings.grafana_internal_url.rstrip("/"), "")
        headers[key] = value
    return headers


def load_json_setting(state: AppState, key: str, default: dict[str, Any]) -> dict[str, Any]:
    raw = state.db.get_setting(key)
    if not raw:
        return dict(default)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return dict(default)
    if not isinstance(payload, dict):
        return dict(default)
    return {**default, **payload}


def default_mqtt_username() -> str:
    if settings.mqtt_username:
        return settings.mqtt_username
    if str(settings.mqtt_host or "").strip() == "mosquitto":
        return "axpert"
    return ""


def default_mqtt_config() -> dict[str, Any]:
    return {
        "enabled": settings.mqtt_enabled,
        "host": settings.mqtt_host,
        "port": settings.mqtt_port,
        "username": default_mqtt_username(),
        "password": settings.mqtt_password,
        "topic_prefix": settings.mqtt_topic_prefix,
        "client_id": settings.mqtt_client_id,
        "device_name": settings.mqtt_device_name,
        "discovery_enabled": settings.mqtt_discovery_enabled,
        "discovery_prefix": settings.mqtt_discovery_prefix,
        "enable_commands": settings.mqtt_enable_commands,
    }


def normalize_mqtt_config(config: dict[str, Any]) -> dict[str, Any]:
    normalized = {**default_mqtt_config(), **config}
    if managed_local_mqtt(normalized):
        if not str(normalized.get("username") or "").strip():
            normalized["username"] = default_mqtt_username() or "axpert"
        if not normalized.get("password") and settings.mqtt_password:
            normalized["password"] = settings.mqtt_password
    return normalized


def load_saved_mqtt_config(db: Database) -> dict[str, Any]:
    raw = db.get_setting(MQTT_CONFIG_KEY)
    if not raw:
        return default_mqtt_config()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return default_mqtt_config()
    if not isinstance(payload, dict):
        return default_mqtt_config()
    return normalize_mqtt_config(payload)


def managed_local_mqtt(config: dict[str, Any]) -> bool:
    return str(config.get("host") or "").strip() == "mosquitto"


def _is_likely_bms_device(name: str, service_uuids: list[str] | None) -> bool:
    normalized_name = name.lower()
    if any(token in normalized_name for token in ["bms", "battery", "jbd", "jk", "daly", "seplos", "pylon"]):
        return True
    known_services = {"0000ffe0-0000-1000-8000-00805f9b34fb", "0000fff0-0000-1000-8000-00805f9b34fb"}
    if service_uuids:
        for service_uuid in service_uuids:
            if service_uuid.lower() in known_services:
                return True
    return False


_MOSQUITTO_CONF_PATH = MOSQUITTO_CONFIG_DIR / "mosquitto.conf"
_MOSQUITTO_CONF_CONTENT = (
    "persistence true\n"
    "persistence_location /mosquitto/data/\n\n"
    "listener 1883 0.0.0.0\n"
    "listener_allow_anonymous false\n"
    "password_file /mosquitto/config/passwd\n"
)


def write_managed_mqtt_password_file(username: str, password: str) -> None:
    MOSQUITTO_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not _MOSQUITTO_CONF_PATH.exists():
        _MOSQUITTO_CONF_PATH.write_text(_MOSQUITTO_CONF_CONTENT)
    subprocess.run(
        ["mosquitto_passwd", "-b", "-c", str(MOSQUITTO_PASSWD_PATH), username, password],
        check=True,
        capture_output=True,
        text=True,
    )
    os.chmod(MOSQUITTO_PASSWD_PATH, 0o644)


def restart_managed_mqtt_broker() -> None:
    docker_socket = Path("/var/run/docker.sock")
    if docker_socket.exists():
        request = b"POST /v1.41/containers/axpert-mosquitto/restart?t=10 HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(str(docker_socket))
            client.sendall(request)
            chunks: list[bytes] = []
            while True:
                chunk = client.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        response = b"".join(chunks).decode("utf8", errors="replace")
        status_line = response.splitlines()[0] if response else ""
        if " 204 " in status_line:
            return
        raise RuntimeError(f"Docker socket restart failed: {status_line or 'empty response'}")

    subprocess.run(
        ["docker", "restart", "axpert-mosquitto"],
        check=True,
        capture_output=True,
        text=True,
    )


def managed_mqtt_broker_ip() -> str | None:
    docker_socket = Path("/var/run/docker.sock")
    if not docker_socket.exists():
        return None
    request = b"GET /v1.41/containers/axpert-mosquitto/json HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect(str(docker_socket))
        client.sendall(request)
        chunks: list[bytes] = []
        while True:
            chunk = client.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
    response = b"".join(chunks)
    if not response:
        return None
    status_line = response.splitlines()[0].decode("utf8", errors="replace")
    if " 200 " not in status_line:
        return None
    header_sep = response.find(b"\r\n\r\n")
    if header_sep == -1:
        return None
    try:
        payload = json.loads(response[header_sep + 4 :].decode("utf8", errors="replace"))
    except json.JSONDecodeError:
        return None
    networks = payload.get("NetworkSettings", {}).get("Networks", {})
    for network in networks.values():
        ip_address = str(network.get("IPAddress") or "").strip()
        if ip_address:
            return ip_address
    return None


def effective_mqtt_config(config: dict[str, Any]) -> dict[str, Any]:
    if not managed_local_mqtt(config):
        return config
    if str(config.get("host") or "").strip() != "mosquitto":
        return config
    broker_ip = managed_mqtt_broker_ip()
    if not broker_ip:
        return config
    patched = dict(config)
    patched["host"] = broker_ip
    return patched


def battery_profile_with_computed(profile: dict[str, Any]) -> dict[str, Any]:
    profile = dict(profile)
    cell_count = int(profile.get("cell_count", 0) or 0)
    nominal_cell = float(profile.get("nominal_cell_voltage", 0) or 0)
    top_balance_cell = float(profile.get("top_balance_cell_voltage", 0) or 0)
    profile["computed"] = {
        "nominal_pack_voltage": round(cell_count * nominal_cell, 2) if cell_count and nominal_cell else 0.0,
        "top_balance_pack_voltage": round(cell_count * top_balance_cell, 2) if cell_count and top_balance_cell else 0.0,
        "estimated_pack_energy_kwh": round((float(profile.get("total_ah", 0) or 0) * cell_count * nominal_cell) / 1000.0, 2)
        if profile.get("total_ah") and cell_count and nominal_cell else 0.0,
        "recommended_daily_soc_window": f"{int(profile.get('daily_reserve_soc_percent', 20) or 20)}% - {int(profile.get('daily_target_max_soc_percent', 100) or 100)}%",
    }
    return profile


def current_battery_settings_from_snapshot(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    if not snapshot:
        return {
            "source": "none",
            "configured": {},
            "live": {},
        }
    metrics = snapshot.get("metrics", {})
    rated = snapshot.get("static_info", {}).get("rated_information", {}) or {}
    return {
        "source": snapshot.get("source", "usb"),
        "configured": {
            "battery_type": rated.get("battery_type", metrics.get("battery_type")),
            "battery_cutoff_voltage": rated.get("battery_cutoff_voltage", metrics.get("battery_cutoff_voltage")),
            "battery_bulk_voltage": rated.get("battery_bulk_voltage", metrics.get("battery_bulk_voltage")),
            "battery_float_voltage": rated.get("battery_float_voltage", metrics.get("battery_float_voltage")),
            "max_ac_charging_current": rated.get("max_ac_charging_current", metrics.get("max_ac_charging_current")),
            "max_charging_current": rated.get("max_charging_current", metrics.get("max_charging_current")),
            "charger_source_priority": rated.get("charger_source_priority", metrics.get("charger_source_priority")),
            "output_source_priority": rated.get("output_source_priority", metrics.get("output_source_priority")),
            "ac_input_range": rated.get("ac_input_range", metrics.get("ac_input_range")),
            "ac_output_voltage": rated.get("ac_output_voltage", metrics.get("ac_output_voltage")),
            "ac_output_frequency": rated.get("ac_output_frequency", metrics.get("ac_output_frequency")),
            "battery_nominal_voltage": rated.get("battery_nominal_voltage", metrics.get("battery_nominal_voltage")),
            "battery_recharge_voltage": rated.get("battery_recharge_voltage", metrics.get("battery_recharge_voltage")),
            "battery_recharge_capacity": rated.get("battery_recharge_capacity", metrics.get("battery_recharge_capacity")),
            "battery_redischarge_capacity": rated.get("battery_redischarge_capacity", metrics.get("battery_redischarge_capacity")),
            "battery_cutoff_capacity": rated.get("battery_cutoff_capacity", metrics.get("battery_cutoff_capacity")),
            "machine_type": rated.get("machine_type", metrics.get("machine_type")),
        },
        "live": {
            "battery_voltage": metrics.get("battery_voltage"),
            "battery_capacity": metrics.get("battery_capacity"),
            "battery_charging_current": metrics.get("battery_charging_current"),
            "battery_discharge_current": metrics.get("battery_discharge_current"),
        },
    }


def build_battery_preset(preset_id: str) -> dict[str, Any]:
    if preset_id not in BATTTERY_PRESET_DEFINITIONS:
        raise KeyError(preset_id)
    return {**DEFAULT_BATTERY_PROFILE, **BATTTERY_PRESET_DEFINITIONS[preset_id]}


def resolve_inverter_setting_command(setting_key: str, selected_value: str) -> dict[str, str]:
    options = INVERTER_SETTING_OPTIONS.get(setting_key)
    if not options:
        raise KeyError(setting_key)
    selection = str(selected_value).strip()
    for option in options:
        if selection in {
            str(option.get("label", "")).strip(),
            str(option.get("value", "")).strip(),
            str(option.get("command", "")).strip(),
        }:
            return {
                "command_name": str(option["command_name"]),
                "command": str(option["command"]),
                "label": str(option["label"]),
                "value": str(option["value"]),
            }
    raise ValueError(f"Unsupported value for {setting_key}: {selected_value}")


def principal_from_request(
    session_token: str | None = Cookie(default=None),
    state: AppState = Depends(get_state),
) -> Principal:
    if session_token:
        user = state.db.get_user_by_token(session_token)
        if user:
            return Principal(username=user["username"], role=user["role"], authenticated=True)
    return Principal(username="guest", role="guest", authenticated=False)


def require_action_secret(state: AppState, principal: Principal, action_secret: str) -> None:
    user = state.db.get_user_by_username(principal.username)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")
    if not (verify_secret(action_secret, user.get("action_pin_hash")) or verify_secret(action_secret, user.get("password_hash"))):
        state.db.record_audit_event(principal.username, "admin_action_auth", "failure", {})
        raise HTTPException(status_code=401, detail="Privileged action confirmation failed")


def require_role(minimum_role: str):
    def dependency(principal: Principal = Depends(principal_from_request)) -> Principal:
        if ROLE_ORDER[principal.role] < ROLE_ORDER[minimum_role]:
            raise HTTPException(status_code=403, detail="Insufficient privileges")
        return principal

    return dependency


@app.get("/")
async def root() -> FileResponse:
    return FileResponse(Path(__file__).with_name("static") / "index.html")


@app.get("/statistics")
async def statistics_page() -> FileResponse:
    return FileResponse(Path(__file__).with_name("static") / "statistics.html")


@app.get("/admin")
async def admin_page() -> FileResponse:
    return FileResponse(Path(__file__).with_name("static") / "admin.html")


@app.get("/bms")
async def bms_page() -> FileResponse:
    return FileResponse(Path(__file__).with_name("static") / "bms.html")


@app.get("/audit")
async def audit_page() -> FileResponse:
    return FileResponse(Path(__file__).with_name("static") / "audit.html")


@app.get("/api/v1/system/status")
async def system_status(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    latest = state.db.get_latest_sample()
    lic = state.license.current_status()
    return {
        "service": settings.app_name,
        "mqtt_enabled": state.mqtt.enabled,
        "mqtt_connected": state.mqtt.public_config()["mqtt_connected"],
        "guest_read_enabled": settings.allow_guest_read,
        "scan_interval": state.poller.scan_interval,
        "https_enabled": state.tls.cert_path.exists() and state.tls.key_path.exists(),
        "https_port": settings.https_port,
        "latest_sample": latest,
        "last_error": state.poller.last_error,
        "license": lic.to_dict(),
    }


def _enforce_guest_read(principal: Principal) -> None:
    if not principal.authenticated:
        raise HTTPException(status_code=401, detail="Authentication required")


def _enforce_authenticated(principal: Principal) -> None:
    if not principal.authenticated:
        raise HTTPException(status_code=401, detail="Authentication required")


@app.get("/grafana")
async def grafana_redirect(principal: Principal = Depends(principal_from_request)) -> RedirectResponse:
    _enforce_guest_read(principal)
    return RedirectResponse(url="/grafana/")


@app.api_route("/grafana/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
async def grafana_proxy(
    path: str,
    request: Request,
    principal: Principal = Depends(principal_from_request),
) -> Response:
    _enforce_guest_read(principal)
    upstream_url = f"{settings.grafana_internal_url.rstrip('/')}{build_upstream_path(path)}"
    if request.url.query:
        upstream_url = f"{upstream_url}?{request.url.query}"
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=30.0) as client:
            upstream = await client.request(
                request.method,
                upstream_url,
                content=await request.body(),
                headers=build_proxy_headers(request),
            )
    except httpx.RequestError as exc:
        _LOGGER.warning("Grafana proxy request failed: %s", exc)
        raise HTTPException(status_code=502, detail="Grafana is not reachable") from exc
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=build_proxy_response_headers(upstream),
    )


@app.get("/api/v1/inverter/current")
async def inverter_current(principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    if state.poller.latest_snapshot is None:
        latest = state.db.get_latest_sample()
        if latest is None:
            raise HTTPException(status_code=503, detail="No inverter data available yet")
        return latest
    return state.poller.latest_snapshot


@app.get("/api/v1/inverter/history")
async def inverter_history(hours: int = 24, principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    _enforce_guest_read(principal)
    return state.poller.get_history(hours=hours)


@app.get("/api/v1/inverter/statistics")
async def inverter_statistics(hours: int = 24, principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.poller.get_statistics(hours=hours)


@app.get("/api/v1/inverter/statistics/view")
async def inverter_statistics_view(
    period: str = "daily",
    points: int = 30,
    date_from: str | None = None,
    date_to: str | None = None,
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    allowed_periods = {"daily", "weekly", "monthly", "yearly"}
    if period not in allowed_periods and not (date_from or date_to):
        raise HTTPException(status_code=400, detail="Invalid statistics period")
    if date_from:
        try:
            __import__("datetime").date.fromisoformat(date_from)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date_from format")
    if date_to:
        try:
            __import__("datetime").date.fromisoformat(date_to)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date_to format")
    return state.poller.get_statistics_view(period=period, points=points, date_from=date_from, date_to=date_to)


@app.get("/api/v1/inverter/totals")
async def inverter_totals(hours: int = 24, principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.poller.get_totals(hours=hours)


@app.get("/api/v1/inverter/totals/today")
async def inverter_today_totals(principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.poller.get_today_totals()


@app.get("/api/v1/dashboard/summary")
async def dashboard_summary(principal: Principal = Depends(principal_from_request), state: AppState = Depends(get_state)) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.poller.get_dashboard_summary()


@app.get("/api/v1/automation/night-tariff")
async def get_night_tariff_automation(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.automation.get_status()


@app.put("/api/v1/automation/night-tariff")
async def set_night_tariff_automation(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    require_action_secret(state, principal, str(payload.get("action_secret", "")))
    clean_payload = dict(payload)
    clean_payload.pop("action_secret", None)
    try:
        config = state.automation.update_config(clean_payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    state.db.record_audit_event(principal.username, "set_night_tariff_automation", "success", config)
    if "enabled" in clean_payload and not config["enabled"]:
        await state.automation.apply_disabled_revert(reason="automation_disabled_manual_save")
    return state.automation.get_status()


@app.get("/api/v1/inverter/command-presets")
async def inverter_command_presets(principal: Principal = Depends(principal_from_request)) -> list[dict[str, str]]:
    _enforce_guest_read(principal)
    return COMMAND_PRESETS


@app.get("/api/v1/battery/profile")
async def battery_profile(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return battery_profile_with_computed(load_json_setting(state, "battery_profile", DEFAULT_BATTERY_PROFILE))


@app.get("/api/v1/battery/presets")
async def battery_presets(
    principal: Principal = Depends(principal_from_request),
) -> list[dict[str, Any]]:
    _enforce_guest_read(principal)
    return [battery_profile_with_computed(build_battery_preset(preset_id)) for preset_id in BATTTERY_PRESET_DEFINITIONS]


@app.get("/api/v1/battery/settings/current")
async def current_battery_settings(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    snapshot = state.poller.latest_snapshot or state.db.get_latest_sample()
    return current_battery_settings_from_snapshot(snapshot)


@app.get("/api/v1/inverter/settings/options")
async def inverter_setting_options(
    principal: Principal = Depends(principal_from_request),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return INVERTER_SETTING_OPTIONS


@app.get("/api/v1/inverter/settings/numeric")
async def inverter_numeric_options(
    principal: Principal = Depends(principal_from_request),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return {key: {"min": spec["min"], "max": spec["max"], "step": spec["step"], "unit": spec["unit"]} for key, spec in NUMERIC_WRITE_COMMANDS.items()}


@app.get("/api/v1/inverter/settings/flags")
async def inverter_flags(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Query QFLAG and return parsed enable/disable flags."""
    _enforce_guest_read(principal)
    try:
        raw = await state.poller.execute_command(CommandRequest(command="QFLAG", payload={}, actor="system"))
        # Parse ExxxDyyy format
        import re as _re
        groups = _re.findall(r"([ED])([a-z]+)", raw)
        flags: dict[str, dict[str, Any]] = {}
        for prefix, letters in groups:
            enabled = prefix == "E"
            for letter in letters:
                meta = FLAG_DEFINITIONS.get(letter, {"label": f"Flag {letter}", "command_name": f"toggle_{letter}"})
                flags[letter] = {"label": meta["label"], "enabled": enabled, "command_name": meta["command_name"]}
        return {"raw": raw, "flags": flags}
    except Exception as exc:
        return {"raw": "", "flags": {}, "error": str(exc)}


@app.get("/api/v1/inverter/settings/equalization")
async def inverter_equalization(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Query QBEQI and return parsed equalization settings."""
    _enforce_guest_read(principal)
    try:
        raw = await state.poller.execute_command(CommandRequest(command="QBEQI", payload={}, actor="system"))
        import re as _re
        # Strip any trailing non-printable / CRC artefacts
        clean = _re.sub(r"[^\x20-\x7E]", "", raw).strip()
        parts = clean.split()
        def _safe_int(idx: int, default: int = 0) -> int:
            if idx >= len(parts):
                return default
            m = _re.search(r"-?\d+", parts[idx])
            return int(m.group()) if m else default
        def _safe_float(idx: int, default: float = 0.0) -> float:
            if idx >= len(parts):
                return default
            m = _re.search(r"-?\d+(?:\.\d+)?", parts[idx])
            return float(m.group()) if m else default
        return {
            "raw": clean,
            "enabled": parts[0] == "1" if len(parts) > 0 else False,
            "time_minutes": _safe_int(1),
            "period_days": _safe_int(2),
            "timeout_minutes": _safe_int(3),
            "max_current": _safe_int(4),
            "voltage": _safe_float(5),
            "realtime_active": parts[8] == "1" if len(parts) > 8 else False,
        }
    except Exception as exc:
        return {"raw": "", "error": str(exc)}


@app.get("/api/v1/inverter/settings/led")
async def inverter_led(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Query QLED and return LED settings."""
    _enforce_guest_read(principal)
    try:
        raw = await state.poller.execute_command(CommandRequest(command="QLED", payload={}, actor="system"))
        import re as _re
        # Strip CRC/non-printable artefacts and trailing non-digit garbage
        clean = _re.sub(r"[^\x20-\x7E]", "", raw).strip()
        tokens = clean.split()
        # Token 0: status digit, Token 1: packed data (27-digit color string + possible CRC chars)
        status_raw = int(_re.search(r"\d+", tokens[0]).group()) if tokens else 0
        packed = _re.sub(r"[^0-9]", "", tokens[1]) if len(tokens) > 1 else ""

        # LED status labels (vendor app: Enable/Disable + effect)
        LED_STATUS_LABELS = {0: "Disabled", 1: "Enabled – Breathing", 2: "Enabled – Solid", 3: "Enabled – Right Scrolling"}
        LED_EFFECT_LABELS = {0: "Disabled", 1: "Breathing", 2: "Solid", 3: "Right Scrolling"}
        status_label = LED_STATUS_LABELS.get(status_raw, f"Enabled ({status_raw})" if status_raw else "Disabled")
        effect_label = LED_EFFECT_LABELS.get(status_raw, f"Unknown ({status_raw})")

        # Parse color data: 27 digits = 3 RGB colors (3 digits each channel)
        colors = []
        COLOR_PRESETS = {
            "Violet – White – Sky Blue": [(148, 0, 211), (255, 255, 255), (0, 255, 255)],
            "White – Yellow – Green": [(255, 255, 255), (255, 255, 0), (0, 255, 0)],
        }
        color_preset = None
        if len(packed) >= 27:
            color_digits = packed[:27]
            for i in range(0, 27, 9):
                r = int(color_digits[i:i + 3])
                g = int(color_digits[i + 3:i + 6])
                b = int(color_digits[i + 6:i + 9])
                colors.append({"r": r, "g": g, "b": b, "hex": f"#{r:02x}{g:02x}{b:02x}"})
            color_tuples = [(c["r"], c["g"], c["b"]) for c in colors]
            for name, preset in COLOR_PRESETS.items():
                if color_tuples == preset:
                    color_preset = name
                    break

        result = {
            "raw": clean,
            "status": status_raw,
            "status_label": status_label,
            "enabled": status_raw > 0,
            "effect": effect_label,
            "colors": colors,
            "color_preset": color_preset,
            "color_data": packed[:27] if len(packed) >= 27 else packed,
        }
        state.db.record_audit_event(principal.username, "Read LED status", "success", {
            "status": status_label,
            "color_preset": color_preset or "Custom",
        })
        return result
    except Exception as exc:
        return {"raw": "", "error": str(exc)}


@app.get("/api/v1/inverter/settings/defaults")
async def inverter_defaults(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Query QDI to get factory default settings."""
    _enforce_guest_read(principal)
    try:
        raw = await state.poller.execute_command(CommandRequest(command="QDI", payload={}, actor="system"))
        import re as _re
        parts = _re.findall(r"-?\d+(?:\.\d+)?", raw)
        labels = [
            "output_voltage", "output_frequency", "max_ac_charging_current",
            "battery_cutoff_voltage", "battery_bulk_voltage", "battery_float_voltage",
            "battery_recharge_voltage", "max_charging_current",
            "ac_input_range", "output_source_priority", "charger_source_priority",
            "battery_type", "buzzer", "power_saving", "overload_restart",
            "over_temp_restart", "lcd_auto_return", "alarm_primary_source",
            "backlight", "overload_fault", "beeps_primary_interrupt",
        ]
        defaults = {labels[i]: parts[i] for i in range(min(len(labels), len(parts)))}
        if len(parts) > 22:
            defaults["back_to_discharge_voltage"] = parts[22]
        if len(parts) > 25:
            defaults["max_battery_discharge_current"] = parts[25]
        return {"raw": raw, "defaults": defaults}
    except Exception as exc:
        return {"raw": "", "defaults": {}, "error": str(exc)}


@app.get("/api/v1/inverter/settings/charging-current-options")
async def inverter_charging_current_options(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Query QMCHGCR and QMUCHGCR for supported current steps."""
    _enforce_guest_read(principal)
    result: dict[str, Any] = {}
    try:
        raw_chg = await state.poller.execute_command(CommandRequest(command="QMCHGCR", payload={}, actor="system"))
        result["max_charging_current_options"] = [int(x) for x in raw_chg.split() if x.isdigit()]
    except Exception:
        result["max_charging_current_options"] = []
    try:
        raw_uchg = await state.poller.execute_command(CommandRequest(command="QMUCHGCR", payload={}, actor="system"))
        result["max_utility_charging_current_options"] = [int(x) for x in raw_uchg.split() if x.isdigit()]
    except Exception:
        result["max_utility_charging_current_options"] = []
    return result


@app.get("/api/v1/inverter/settings/all")
async def inverter_settings_all(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Return combined current inverter settings from QPIRI snapshot + QFLAG + QBEQI."""
    _enforce_guest_read(principal)
    snapshot = state.poller.latest_snapshot or state.db.get_latest_sample()
    battery = current_battery_settings_from_snapshot(snapshot)
    flags_resp = await inverter_flags(principal, state)
    eq_resp = await inverter_equalization(principal, state)
    return {
        "configured": battery.get("configured", {}),
        "live": battery.get("live", {}),
        "flags": flags_resp.get("flags", {}),
        "equalization": {k: v for k, v in eq_resp.items() if k != "raw"},
        "options": INVERTER_SETTING_OPTIONS,
        "numeric": {key: {"min": spec["min"], "max": spec["max"], "step": spec["step"], "unit": spec["unit"]} for key, spec in NUMERIC_WRITE_COMMANDS.items()},
        "flag_definitions": FLAG_DEFINITIONS,
    }


@app.post("/api/v1/inverter/settings/snapshot")
async def save_settings_snapshot(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Take a snapshot of all current inverter settings and save it."""
    snapshot = state.poller.latest_snapshot or state.db.get_latest_sample()
    battery = current_battery_settings_from_snapshot(snapshot)
    snapshot_data = {
        "taken_at": utc_now().isoformat(),
        "taken_by": principal.username,
        "configured": battery.get("configured", {}),
    }
    # Try to get flags
    try:
        flags_resp = await inverter_flags(principal, state)
        snapshot_data["flags"] = flags_resp.get("flags", {})
    except Exception:
        snapshot_data["flags"] = {}
    # Try to get equalization
    try:
        eq_resp = await inverter_equalization(principal, state)
        snapshot_data["equalization"] = {k: v for k, v in eq_resp.items() if k != "raw"}
    except Exception:
        snapshot_data["equalization"] = {}
    # Load existing snapshots and append
    existing_raw = state.db.get_setting("inverter_settings_snapshots")
    existing: list[dict[str, Any]] = json.loads(existing_raw) if existing_raw else []
    existing.append(snapshot_data)
    # Keep last 50 snapshots
    if len(existing) > 50:
        existing = existing[-50:]
    state.db.set_setting("inverter_settings_snapshots", existing)
    state.db.record_audit_event(principal.username, "settings_snapshot", "success", snapshot_data)
    return snapshot_data


@app.get("/api/v1/inverter/settings/snapshots")
async def list_settings_snapshots(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    """List saved settings snapshots."""
    _enforce_guest_read(principal)
    raw = state.db.get_setting("inverter_settings_snapshots")
    return json.loads(raw) if raw else []


@app.delete("/api/v1/inverter/settings/snapshots/{snapshot_index}")
async def delete_settings_snapshot(
    snapshot_index: int,
    payload: dict[str, Any] = Body(default={}),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    user = state.db.get_user_by_username(principal.username)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")
    action_secret = str(payload.get("action_secret", ""))
    if not (verify_secret(action_secret, user.get("action_pin_hash")) or verify_secret(action_secret, user.get("password_hash"))):
        state.db.record_audit_event(principal.username, "delete_settings_snapshot_auth", "failure", {"snapshot_index": snapshot_index})
        raise HTTPException(status_code=401, detail="PIN or password required")
    raw = state.db.get_setting("inverter_settings_snapshots")
    snapshots: list[dict[str, Any]] = json.loads(raw) if raw else []
    if snapshot_index < 0 or snapshot_index >= len(snapshots):
        raise HTTPException(status_code=404, detail="Snapshot not found")
    removed = snapshots.pop(snapshot_index)
    state.db.set_setting("inverter_settings_snapshots", snapshots)
    state.db.record_audit_event(principal.username, "delete_settings_snapshot", "success", {
        "snapshot_index": snapshot_index,
        "snapshot_taken_at": removed.get("taken_at"),
        "snapshot_taken_by": removed.get("taken_by"),
    })
    return {"status": "deleted", "snapshot_index": snapshot_index, "remaining": len(snapshots)}


@app.get("/api/v1/inverter/settings/changelog")
async def settings_changelog(
    limit: int = 50,
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    """Return audit log entries for inverter setting changes."""
    _enforce_guest_read(principal)
    all_events = state.db.list_audit_events(limit=500)
    setting_actions = {"command_auth", "command_blocked", "settings_snapshot", "snapshot_restore", "delete_settings_snapshot", "restore_factory_defaults"}
    command_prefixes = {"set_", "toggle_", "restore_"}
    result = []
    for ev in all_events:
        action = ev.get("action", "")
        if action in setting_actions or any(action.startswith(p) for p in command_prefixes):
            result.append(ev)
            if len(result) >= limit:
                break
    return result


@app.post("/api/v1/inverter/settings/snapshot/restore")
async def restore_settings_snapshot(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    """Restore all inverter settings from a saved snapshot."""
    user = state.db.get_user_by_username(principal.username)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")
    action_secret = str(payload.get("action_secret", ""))
    if not (verify_secret(action_secret, user.get("action_pin_hash")) or verify_secret(action_secret, user.get("password_hash"))):
        state.db.record_audit_event(principal.username, "snapshot_restore_auth", "failure", {})
        raise HTTPException(status_code=401, detail="PIN or password required")
    snapshot_index = int(payload.get("snapshot_index", -1))
    raw = state.db.get_setting("inverter_settings_snapshots")
    snapshots: list[dict[str, Any]] = json.loads(raw) if raw else []
    if snapshot_index < 0 or snapshot_index >= len(snapshots):
        raise HTTPException(status_code=400, detail="Invalid snapshot index")
    snap = snapshots[snapshot_index]
    cfg = snap.get("configured", {})
    flags = snap.get("flags", {})
    eq = snap.get("equalization", {})

    # Take a snapshot of current state before restoring
    try:
        await save_settings_snapshot(principal, state)
    except Exception:
        pass

    results: list[dict[str, Any]] = []
    errors: list[str] = []

    # Restore dropdown settings
    dropdown_map = {
        "output_source_priority": "output_source_priority",
        "ac_input_range": "ac_input_range",
        "battery_type": "battery_type",
        "charger_source_priority": "charger_source_priority",
        "battery_recharge_capacity": "back_to_grid_capacity",
        "battery_redischarge_capacity": "back_to_discharge_capacity",
        "battery_cutoff_capacity": "battery_cutoff_capacity",
    }
    for cfg_key, option_key in dropdown_map.items():
        value = cfg.get(cfg_key)
        if value is None:
            continue
        options = INVERTER_SETTING_OPTIONS.get(option_key, [])
        opt = next((o for o in options if str(o["value"]) == str(value)), None)
        if opt:
            try:
                resp = await state.poller.execute_command(CommandRequest(command=opt["command"], payload={}, actor=principal.username))
                results.append({"setting": cfg_key, "command": opt["command"], "response": resp})
            except Exception as exc:
                errors.append(f"{cfg_key}: {exc}")

    # Restore numeric settings
    numeric_map = {
        "battery_bulk_voltage": "set_battery_bulk_voltage",
        "battery_float_voltage": "set_battery_float_voltage",
        "battery_cutoff_voltage": "set_battery_cutoff_voltage",
        "max_charging_current": "set_max_charging_current",
        "max_ac_charging_current": "set_max_ac_charging_current",
    }
    for cfg_key, cmd_key in numeric_map.items():
        value = cfg.get(cfg_key)
        if value is None:
            continue
        spec = NUMERIC_WRITE_COMMANDS.get(cmd_key)
        if not spec:
            continue
        try:
            v = float(value)
            if v < spec["min"] or v > spec["max"]:
                errors.append(f"{cfg_key}: value {v} out of range")
                continue
            if isinstance(spec["min"], int):
                v = int(v)
            formatted = spec["format"].format(v)
            raw_cmd = f"{spec['prefix']}{formatted}"
            resp = await state.poller.execute_command(CommandRequest(command=raw_cmd, payload={}, actor=principal.username))
            results.append({"setting": cfg_key, "command": raw_cmd, "response": resp})
        except Exception as exc:
            errors.append(f"{cfg_key}: {exc}")

    # Restore flags
    for letter, info in flags.items():
        want_enabled = info.get("enabled", False)
        command = f"PE{letter}" if want_enabled else f"PD{letter}"
        try:
            resp = await state.poller.execute_command(CommandRequest(command=command, payload={}, actor=principal.username))
            results.append({"setting": f"flag_{letter}", "command": command, "response": resp})
        except Exception as exc:
            errors.append(f"flag_{letter}: {exc}")

    # Restore equalization
    if eq.get("enabled") is not None:
        eq_cmd = "PBEQE" if eq["enabled"] else "PBEQD"
        try:
            resp = await state.poller.execute_command(CommandRequest(command=eq_cmd, payload={}, actor=principal.username))
            results.append({"setting": "equalization_enabled", "command": eq_cmd, "response": resp})
        except Exception as exc:
            errors.append(f"equalization_enabled: {exc}")
    eq_numeric = {
        "voltage": "set_equalization_voltage",
        "time_minutes": "set_equalization_time",
        "timeout_minutes": "set_equalization_timeout",
        "period_days": "set_equalization_period",
        "max_current": "set_equalization_max_current",
    }
    for eq_key, cmd_key in eq_numeric.items():
        value = eq.get(eq_key)
        if value is None:
            continue
        spec = NUMERIC_WRITE_COMMANDS.get(cmd_key)
        if not spec:
            continue
        try:
            v = float(value)
            if v < spec["min"] or v > spec["max"]:
                continue
            if isinstance(spec["min"], int):
                v = int(v)
            formatted = spec["format"].format(v)
            raw_cmd = f"{spec['prefix']}{formatted}"
            resp = await state.poller.execute_command(CommandRequest(command=raw_cmd, payload={}, actor=principal.username))
            results.append({"setting": f"eq_{eq_key}", "command": raw_cmd, "response": resp})
        except Exception as exc:
            errors.append(f"eq_{eq_key}: {exc}")

    state.db.record_audit_event(principal.username, "snapshot_restore", "success", {
        "snapshot_index": snapshot_index,
        "snapshot_taken_at": snap.get("taken_at"),
        "commands_sent": len(results),
        "errors": len(errors),
    })
    return {"status": "ok", "commands_sent": results, "errors": errors, "snapshot_taken_at": snap.get("taken_at")}


@app.put("/api/v1/battery/profile")
async def set_battery_profile(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    require_action_secret(state, principal, str(payload.get("action_secret", "")))
    profile = {**DEFAULT_BATTERY_PROFILE, **payload}
    profile.pop("action_secret", None)
    state.db.set_setting("battery_profile", profile)
    state.db.record_audit_event(principal.username, "set_battery_profile", "success", profile)
    return battery_profile_with_computed(profile)


@app.post("/api/v1/battery/profile/apply-preset")
async def apply_battery_preset(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    require_action_secret(state, principal, str(payload.get("action_secret", "")))
    preset_id = str(payload.get("preset_id", ""))
    if preset_id not in BATTTERY_PRESET_DEFINITIONS:
        raise HTTPException(status_code=400, detail="Unknown battery preset")
    profile = build_battery_preset(preset_id)
    state.db.set_setting("battery_profile", profile)
    state.db.record_audit_event(principal.username, "apply_battery_preset", "success", {"preset_id": preset_id})
    return battery_profile_with_computed(profile)


@app.get("/api/v1/bms/config")
async def bms_config(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    return load_json_setting(state, "bms_config", DEFAULT_BMS_CONFIG)


@app.get("/api/v1/bms/protocols")
async def bms_protocols(
    principal: Principal = Depends(principal_from_request),
) -> list[dict[str, Any]]:
    _enforce_guest_read(principal)
    return BMS_PROTOCOL_OPTIONS


@app.put("/api/v1/bms/config")
async def set_bms_config(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    require_action_secret(state, principal, str(payload.get("action_secret", "")))
    config = {**DEFAULT_BMS_CONFIG, **payload}
    config.pop("action_secret", None)
    protocol_map = {item["id"]: item for item in BMS_PROTOCOL_OPTIONS}
    protocol_id = config.get("protocol")
    if protocol_id not in protocol_map:
        raise HTTPException(status_code=400, detail="Unsupported BMS protocol")
    selected_transport = str(config.get("transport") or "").strip().lower()
    if selected_transport not in {"can", "rs485", "service", "bluetooth"}:
        raise HTTPException(status_code=400, detail="Unsupported BMS transport")
    protocol_transport = str(protocol_map[protocol_id].get("transport") or "").strip().lower()
    if selected_transport != protocol_transport:
        raise HTTPException(status_code=400, detail="Protocol does not match selected transport")
    if selected_transport == "bluetooth":
        config["interface_name"] = ""
        config["baud_rate"] = 0
    if selected_transport != "bluetooth":
        config["bluetooth_adapter"] = ""
        config["bluetooth_address"] = ""
        config["bluetooth_name"] = ""
    state.db.set_setting("bms_config", config)
    state.db.record_audit_event(principal.username, "set_bms_config", "success", config)
    return config


@app.get("/api/v1/bms/bluetooth/discover")
async def bms_bluetooth_discover(
    timeout_seconds: int = 6,
    principal: Principal = Depends(require_role("admin")),
) -> dict[str, Any]:
    if BleakScanner is None:
        raise HTTPException(status_code=503, detail="Bluetooth scanner not available (install bleak and BlueZ runtime dependencies)")
    scan_timeout = max(3, min(timeout_seconds, 20))
    try:
        discovered_devices = await BleakScanner.discover(timeout=scan_timeout, return_adv=True)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Bluetooth discovery failed: {exc}") from exc

    devices: list[dict[str, Any]] = []
    if isinstance(discovered_devices, dict):
        iterator: list[tuple[Any, Any]] = list(discovered_devices.items())
    else:
        iterator = [(getattr(device, "address", ""), (device, None)) for device in discovered_devices]

    for address, payload in iterator:
        if isinstance(payload, tuple):
            device = payload[0]
            advertisement = payload[1]
        else:
            device = payload
            advertisement = None
        service_uuids = [str(item) for item in ((advertisement.service_uuids or []) if advertisement else [])]
        name = str(getattr(device, "name", None) or (advertisement.local_name if advertisement else None) or "Unknown")
        manufacturer_data = {
            hex(int(k)): str(v.hex())
            for k, v in ((advertisement.manufacturer_data or {}).items() if advertisement else [])
        }
        devices.append(
            {
                "address": str(address or getattr(device, "address", "")).upper(),
                "name": name,
                "rssi": advertisement.rssi if advertisement else None,
                "service_uuids": service_uuids,
                "manufacturer_data": manufacturer_data,
                "is_likely_bms": _is_likely_bms_device(name, service_uuids),
            }
        )
    devices.sort(key=lambda item: (not item.get("is_likely_bms", False), -(item.get("rssi") or -999)))
    return {
        "scanned_seconds": scan_timeout,
        "devices": devices,
        "message": "Bluetooth scan complete. Devices flagged as likely BMS are ranked first.",
    }


@app.get("/api/v1/bms/status")
async def bms_status(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    config = load_json_setting(state, "bms_config", DEFAULT_BMS_CONFIG)
    transport = str(config.get("transport", "can") or "can")
    bluetooth_live = state.bms_ble.latest_payload if transport == "bluetooth" else None
    if not config.get("enabled"):
        integration_state = "not_configured"
        message = "BMS integration is disabled. Configure CAN/RS485/Service/Bluetooth settings to prepare for direct BMS decoding."
    elif transport == "bluetooth":
        if bluetooth_live and bluetooth_live.get("metrics"):
            integration_state = "bluetooth_live"
            message = "Bluetooth BMS telemetry is live. Values below are currently sourced from the selected BLE battery device."
        else:
            integration_state = "configured_pending_bluetooth_integration"
            if state.bms_ble.last_error:
                message = f"Bluetooth BMS is configured but polling failed: {state.bms_ble.last_error}"
            else:
                message = "Bluetooth BMS is configured and polling is in progress. Live metrics will appear after successful decode."
    else:
        integration_state = "configured_pending_can_integration"
        message = "Transport configuration is stored and ready for future direct BMS decoding. Current live values come from inverter polling until direct BMS support is added."
    profile = battery_profile_with_computed(load_json_setting(state, "battery_profile", DEFAULT_BATTERY_PROFILE))
    latest = state.poller.latest_snapshot or state.db.get_latest_sample() or {}
    metrics = latest.get("metrics", {})
    if bluetooth_live and isinstance(bluetooth_live.get("metrics"), dict):
        merged_metrics = {**metrics, **bluetooth_live["metrics"]}
    else:
        merged_metrics = metrics
    return {
        "configured": bool(config.get("enabled")),
        "integration_state": integration_state,
        "transport": transport,
        "interface_name": config.get("interface_name", "can0"),
        "bluetooth_adapter": config.get("bluetooth_adapter", "hci0"),
        "bluetooth_address": config.get("bluetooth_address", ""),
        "bluetooth_name": config.get("bluetooth_name", ""),
        "protocol": config.get("protocol", "easun_external_can_500k"),
        "device_label": config.get("device_label", "Battery BMS"),
        "poll_interval_seconds": config.get("poll_interval_seconds", 2),
        "soc_from_can": None,
        "soh_from_can": None,
        "soc_soh_source": "bluetooth_live" if bluetooth_live else "pending_direct_transport_decode",
        "bluetooth_live_collected_at": bluetooth_live.get("collected_at") if bluetooth_live else None,
        "bluetooth_last_error": state.bms_ble.last_error if transport == "bluetooth" else None,
        "live_metrics": {
            "battery_voltage": merged_metrics.get("battery_voltage"),
            "battery_capacity": merged_metrics.get("battery_capacity"),
            "battery_charging_current": merged_metrics.get("battery_charging_current"),
            "battery_discharge_current": merged_metrics.get("battery_discharge_current"),
            "heat_sink_temperature": merged_metrics.get("heat_sink_temperature"),
        },
        "battery_profile": profile,
        "message": message,
    }


@app.websocket("/ws/live")
async def websocket_live(
    socket: WebSocket,
    session_token: str | None = Cookie(default=None),
    state: AppState = Depends(get_state),
) -> None:
    if not session_token:
        await socket.close(code=4401, reason="Authentication required")
        return
    user = state.db.get_user_by_token(session_token)
    if not user:
        await socket.close(code=4401, reason="Authentication required")
        return
    await socket.accept()
    queue = poller.subscribe()
    try:
        while True:
            payload = await queue.get()
            await socket.send_text(json.dumps(payload))
    except WebSocketDisconnect:
        pass
    finally:
        poller.unsubscribe(queue)


@app.post("/api/v1/auth/login")
async def login(
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    user = state.db.get_user_by_username(username)
    if not user or not verify_secret(password, user["password_hash"]):
        state.db.record_audit_event(username, "login", "failure", {})
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = state.db.create_session(user["id"])
    response.set_cookie("session_token", token, httponly=True, samesite="lax")
    state.db.record_audit_event(username, "login", "success", {})
    return {"username": user["username"], "role": user["role"]}


@app.post("/api/v1/auth/logout")
async def logout(response: Response, session_token: str | None = Cookie(default=None), state: AppState = Depends(get_state)) -> dict[str, str]:
    if session_token:
        state.db.delete_session(session_token)
    response.delete_cookie("session_token")
    return {"status": "ok"}


@app.get("/api/v1/users/me")
async def users_me(principal: Principal = Depends(principal_from_request)) -> dict[str, Any]:
    return asdict(principal)


@app.get("/api/v1/admin/users")
async def admin_users(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    return state.db.list_users()


@app.post("/api/v1/admin/users")
async def admin_create_user(
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form(...),
    action_pin: str | None = Form(default=None),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, str]:
    if role not in ROLE_ORDER or role == "guest":
        raise HTTPException(status_code=400, detail="Invalid role")
    try:
        state.db.create_user(username, hash_secret(password), role, hash_secret(action_pin) if action_pin else None)
    except sqlite3.IntegrityError as exc:
        state.db.record_audit_event(principal.username, "create_user", "failure", {"username": username, "reason": "duplicate_username"})
        raise HTTPException(status_code=409, detail="Username already exists") from exc
    state.db.record_audit_event(principal.username, "create_user", "success", {"username": username, "role": role})
    return {"status": "created"}


@app.delete("/api/v1/admin/users/{user_id}")
async def admin_delete_user(
    user_id: int,
    payload: dict[str, Any] = Body(default={}),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, str]:
    user = state.db.get_user_by_username(principal.username)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")
    action_secret = str(payload.get("action_secret", ""))
    if not (verify_secret(action_secret, user.get("action_pin_hash")) or verify_secret(action_secret, user.get("password_hash"))):
        state.db.record_audit_event(principal.username, "delete_user_auth", "failure", {"user_id": user_id})
        raise HTTPException(status_code=401, detail="PIN or password required")
    users = state.db.list_users()
    target = next((item for item in users if int(item["id"]) == user_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target["username"] == principal.username:
        raise HTTPException(status_code=400, detail="You cannot delete your own active account")
    admin_count = sum(1 for item in users if item.get("role") == "admin")
    if target.get("role") == "admin" and admin_count <= 1:
        raise HTTPException(status_code=400, detail="Cannot delete the last admin user")
    if not state.db.delete_user(user_id):
        raise HTTPException(status_code=404, detail="User not found")
    state.db.record_audit_event(principal.username, "delete_user", "success", {
        "deleted_user_id": user_id,
        "deleted_username": target["username"],
        "deleted_role": target["role"],
    })
    return {"status": "deleted"}


@app.put("/api/v1/account/secrets")
async def update_account_secrets(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("viewer")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    user = state.db.get_user_by_username(principal.username)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")

    current_secret = str(payload.get("current_secret", ""))
    if not (verify_secret(current_secret, user.get("password_hash")) or verify_secret(current_secret, user.get("action_pin_hash"))):
        state.db.record_audit_event(principal.username, "update_account_secrets", "failure", {"reason": "current_secret_invalid"})
        raise HTTPException(status_code=401, detail="Current password or PIN is invalid")

    new_password = str(payload.get("new_password", "")).strip()
    new_action_pin = str(payload.get("new_action_pin", "")).strip()
    if not new_password and not new_action_pin:
        raise HTTPException(status_code=400, detail="Provide a new password or a new action PIN")
    if new_action_pin and (len(new_action_pin) < 4 or len(new_action_pin) > 12):
        raise HTTPException(status_code=400, detail="Action PIN must be between 4 and 12 characters")
    if new_password and len(new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters long")

    state.db.update_user_secrets(
        principal.username,
        password_hash=hash_secret(new_password) if new_password else None,
        pin_hash=hash_secret(new_action_pin) if new_action_pin else None,
    )
    state.db.record_audit_event(
        principal.username,
        "update_account_secrets",
        "success",
        {
            "password_changed": bool(new_password),
            "action_pin_changed": bool(new_action_pin),
        },
    )
    return {
        "status": "updated",
        "password_changed": bool(new_password),
        "action_pin_changed": bool(new_action_pin),
    }


@app.get("/api/v1/config")
async def get_config(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    saved_mqtt = load_saved_mqtt_config(state.db)
    return {
        "scan_interval": state.poller.scan_interval,
        "guest_read_enabled": settings.allow_guest_read,
        "https_enabled": state.tls.cert_path.exists() and state.tls.key_path.exists(),
        "https_port": settings.https_port,
        "mqtt_enabled": bool(saved_mqtt["enabled"]),
        "mqtt_host": str(saved_mqtt["host"]),
        "mqtt_port": int(saved_mqtt["port"]),
        "mqtt_username": str(saved_mqtt["username"]),
        "mqtt_password_configured": bool(saved_mqtt.get("password")),
        "mqtt_topic_prefix": str(saved_mqtt["topic_prefix"]),
        "mqtt_client_id": str(saved_mqtt["client_id"]),
        "mqtt_device_name": str(saved_mqtt["device_name"]),
        "mqtt_discovery_enabled": bool(saved_mqtt["discovery_enabled"]),
        "mqtt_discovery_prefix": str(saved_mqtt["discovery_prefix"]),
        "mqtt_enable_commands": bool(saved_mqtt["enable_commands"]),
        "mqtt_backend_available": state.mqtt.public_config()["mqtt_backend_available"],
        "mqtt_connected": state.mqtt.public_config()["mqtt_connected"],
        "mqtt_local_broker_managed": managed_local_mqtt(saved_mqtt),
    }


@app.put("/api/v1/config/mqtt")
async def set_mqtt_config(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    require_action_secret(state, principal, str(payload.get("action_secret", "")))

    current_config = state.mqtt.config_snapshot()
    next_config = {**current_config}
    if "mqtt_enabled" in payload:
        next_config["enabled"] = bool(payload.get("mqtt_enabled"))
    if "mqtt_host" in payload:
        next_config["host"] = str(payload.get("mqtt_host") or "").strip()
    if "mqtt_port" in payload:
        next_config["port"] = int(payload.get("mqtt_port") or 1883)
    if "mqtt_username" in payload:
        next_config["username"] = str(payload.get("mqtt_username") or "").strip()
    if "mqtt_topic_prefix" in payload:
        next_config["topic_prefix"] = str(payload.get("mqtt_topic_prefix") or "").strip()
    if "mqtt_client_id" in payload:
        next_config["client_id"] = str(payload.get("mqtt_client_id") or "").strip()
    if "mqtt_device_name" in payload:
        next_config["device_name"] = str(payload.get("mqtt_device_name") or "").strip()
    if "mqtt_discovery_enabled" in payload:
        next_config["discovery_enabled"] = bool(payload.get("mqtt_discovery_enabled"))
    if "mqtt_discovery_prefix" in payload:
        next_config["discovery_prefix"] = str(payload.get("mqtt_discovery_prefix") or "").strip()
    if "mqtt_enable_commands" in payload:
        next_config["enable_commands"] = bool(payload.get("mqtt_enable_commands"))

    new_password = str(payload.get("mqtt_password", ""))
    password_changed = bool(new_password)
    if password_changed:
        next_config["password"] = new_password

    if not next_config["host"]:
        raise HTTPException(status_code=400, detail="MQTT host is required")
    if int(next_config["port"]) < 1 or int(next_config["port"]) > 65535:
        raise HTTPException(status_code=400, detail="MQTT port must be between 1 and 65535")
    if not next_config["topic_prefix"]:
        raise HTTPException(status_code=400, detail="MQTT topic prefix is required")
    if not next_config["discovery_prefix"]:
        raise HTTPException(status_code=400, detail="MQTT discovery prefix is required")
    if managed_local_mqtt(next_config):
        if not next_config["username"]:
            raise HTTPException(status_code=400, detail="Local Mosquitto username is required")
        if not next_config.get("password"):
            raise HTTPException(status_code=400, detail="Local Mosquitto password is required")

    credentials_changed = (
        current_config.get("host") != next_config.get("host")
        or current_config.get("port") != next_config.get("port")
        or current_config.get("username") != next_config.get("username")
        or password_changed
    )
    restart_required = False

    if managed_local_mqtt(next_config):
        try:
            write_managed_mqtt_password_file(str(next_config["username"]), str(next_config["password"]))
        except subprocess.CalledProcessError as exc:
            raise HTTPException(status_code=500, detail=f"Failed to update Mosquitto password file: {exc.stderr or exc}") from exc
        restart_required = credentials_changed

    state.db.set_setting(MQTT_CONFIG_KEY, next_config)

    if not restart_required:
        state.mqtt.reconfigure(next_config)

    state.db.record_audit_event(
        principal.username,
        "set_mqtt_config",
        "success",
        {
            "host": next_config["host"],
            "port": next_config["port"],
            "username": next_config["username"],
            "restart_required": restart_required,
            "managed_local_broker": managed_local_mqtt(next_config),
            "password_changed": password_changed,
        },
    )
    result_config = state.mqtt.public_config() if not restart_required else {
        "mqtt_enabled": bool(next_config["enabled"]),
        "mqtt_host": str(next_config["host"]),
        "mqtt_port": int(next_config["port"]),
        "mqtt_username": str(next_config["username"]),
        "mqtt_password_configured": bool(next_config.get("password")),
        "mqtt_topic_prefix": str(next_config["topic_prefix"]),
        "mqtt_client_id": str(next_config["client_id"]),
        "mqtt_device_name": str(next_config["device_name"]),
        "mqtt_discovery_enabled": bool(next_config["discovery_enabled"]),
        "mqtt_discovery_prefix": str(next_config["discovery_prefix"]),
        "mqtt_enable_commands": bool(next_config["enable_commands"]),
        "mqtt_backend_available": True,
        "mqtt_connected": state.mqtt.public_config().get("mqtt_connected", False),
    }
    return {
        **result_config,
        "mqtt_local_broker_managed": managed_local_mqtt(next_config),
        "restart_required": restart_required,
        "status": "saved",
        "message": "MQTT credentials saved. Use the Restart Stack button below to reload the local broker." if restart_required else "MQTT settings updated and client reconnected.",
    }


@app.post("/api/v1/system/restart-stack")
async def restart_stack(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    require_action_secret(state, principal, str(payload.get("action_secret", "")))

    mqtt_config = load_saved_mqtt_config(state.db)
    if not managed_local_mqtt(mqtt_config):
        raise HTTPException(status_code=400, detail="Managed local broker restart is only available when mqtt_host is 'mosquitto'")

    try:
        restart_managed_mqtt_broker()
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="Docker CLI is not available in the backend container") from exc
    except subprocess.CalledProcessError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to restart managed broker: {exc.stderr or exc}") from exc

    reconnect_config = effective_mqtt_config(mqtt_config)

    # Disconnect cleanly so the old (broken) connection doesn't interfere
    try:
        state.mqtt.disconnect()
    except Exception:
        pass

    # Docker DNS for the "mosquitto" hostname can take several seconds to propagate
    # after a container restart. Fire-and-forget: retry in the background so the
    # HTTP response is returned immediately and DNS has time to recover.
    async def _reconnect_after_restart() -> None:
        for attempt in range(15):
            await asyncio.sleep(2.0)
            try:
                state.mqtt.reconfigure(reconnect_config)
                _LOGGER.info("MQTT reconnected after broker restart (attempt %d)", attempt + 1)
                return
            except Exception as exc:
                _LOGGER.warning("MQTT reconnect attempt %d after broker restart failed: %s", attempt + 1, exc)
        _LOGGER.error("MQTT failed to reconnect after broker restart after 15 attempts")

    asyncio.create_task(_reconnect_after_restart())

    state.db.record_audit_event(principal.username, "restart_stack", "success", {"target": "managed_local_broker"})
    return {
        **state.mqtt.public_config(),
        "status": "restarted",
        "message": "Managed local broker restarted. MQTT will reconnect automatically within ~30 seconds.",
    }


@app.put("/api/v1/config/scan-interval")
async def set_scan_interval(
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    scan_interval = int(payload.get("scan_interval", state.poller.scan_interval))
    if scan_interval < 1 or scan_interval > 60:
        raise HTTPException(status_code=400, detail="scan_interval must be between 1 and 60 seconds")
    state.poller.set_scan_interval(scan_interval)
    state.db.set_setting("scan_interval", str(scan_interval))
    state.db.record_audit_event(principal.username, "set_scan_interval", "success", {"scan_interval": scan_interval})
    return {"status": "ok", "scan_interval": scan_interval}


@app.get("/api/v1/admin/audit")
async def admin_audit(
    limit: int = 500,
    actor: str | None = None,
    action: str | None = None,
    status: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    events = state.db.list_audit_events(limit=min(limit, 5000))
    if actor:
        events = [e for e in events if (e.get("actor") or "system") == actor]
    if action:
        events = [e for e in events if e.get("action") == action]
    if status:
        events = [e for e in events if e.get("status") == status]
    if from_date:
        events = [e for e in events if (e.get("created_at") or "") >= from_date]
    if to_date:
        events = [e for e in events if (e.get("created_at") or "") <= to_date]
    return events


# ── Alert events ───────────────────────────────────────────────

@app.get("/api/v1/alert-events")
async def list_alert_events(
    limit: int = 100,
    include_dismissed: bool = False,
    state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    return state.db.list_alert_events(limit=min(limit, 1000), include_dismissed=include_dismissed)


@app.post("/api/v1/alert-events/{event_id}/dismiss")
async def dismiss_alert_event(
    event_id: int,
    state: AppState = Depends(get_state),
    principal: Principal = Depends(require_role("viewer")),
) -> dict[str, Any]:
    ok = state.db.dismiss_alert_event(event_id, dismissed_by=principal.username)
    if not ok:
        raise HTTPException(status_code=404, detail="Alert event not found")
    return {"status": "dismissed", "id": event_id}


@app.post("/api/v1/alert-events/dismiss-all")
async def dismiss_all_alert_events(
    state: AppState = Depends(get_state),
    principal: Principal = Depends(require_role("viewer")),
) -> dict[str, Any]:
    count = state.db.dismiss_all_alert_events(dismissed_by=principal.username)
    return {"status": "dismissed", "count": count}


@app.get("/api/v1/security/tls")
async def tls_status(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    return {
        "cert_path": str(state.tls.cert_path),
        "key_path": str(state.tls.key_path),
        "present": state.tls.cert_path.exists() and state.tls.key_path.exists(),
    }


@app.post("/api/v1/security/tls/generate")
async def tls_generate(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
):
    cert_path, key_path = state.tls.ensure_self_signed()
    state.db.record_audit_event(principal.username, "tls_generate", "success", {"cert_path": str(cert_path)})
    return {"cert_path": str(cert_path), "key_path": str(key_path), "restart_required": True, "https_port": settings.https_port}


@app.post("/api/v1/security/tls/import")
async def tls_import(
    cert: UploadFile = File(...),
    key: UploadFile = File(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
):
    try:
        cert_path, key_path = state.tls.import_material(await cert.read(), await key.read())
    except Exception as exc:
        state.db.record_audit_event(principal.username, "tls_import", "failure", {"error": str(exc)})
        raise HTTPException(status_code=400, detail=f"Invalid certificate or key: {exc}")
    state.db.record_audit_event(principal.username, "tls_import", "success", {"cert_path": str(cert_path)})
    return {"cert_path": str(cert_path), "key_path": str(key_path), "restart_required": True, "https_port": settings.https_port}


# ── Licensing ─────────────────────────────────────────────────────


@app.get("/api/v1/license/status")
async def license_status(
    principal: Principal = Depends(principal_from_request),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    _enforce_guest_read(principal)
    return state.license.current_status().to_dict()


@app.post("/api/v1/license/install")
async def license_install(
    license_file: UploadFile = File(...),
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
):
    content = (await license_file.read()).decode("utf-8", errors="replace").strip()
    result = state.license.install(content)
    if result.valid:
        state.db.record_audit_event(principal.username, "license_install", "success", {"license_id": result.license_id, "licensee": result.licensee})
        return result.to_dict()
    state.db.record_audit_event(principal.username, "license_install", "failure", {"error": result.error})
    raise HTTPException(status_code=400, detail=result.error)


@app.delete("/api/v1/license")
async def license_remove(
    principal: Principal = Depends(require_role("admin")),
    state: AppState = Depends(get_state),
) -> dict[str, str]:
    state.license.remove()
    state.db.record_audit_event(principal.username, "license_remove", "success", {})
    return {"status": "removed"}


@app.post("/api/v1/inverter/commands/{command_name}")
async def inverter_command(
    command_name: str,
    payload: dict[str, Any] = Body(...),
    principal: Principal = Depends(require_role("operator")),
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    user = state.db.get_user_by_username(principal.username)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")
    action_secret = str(payload.get("action_secret", ""))
    if not (verify_secret(action_secret, user.get("action_pin_hash")) or verify_secret(action_secret, user.get("password_hash"))):
        state.db.record_audit_event(principal.username, "command_auth", "failure", {"command": command_name})
        raise HTTPException(status_code=401, detail="Privileged action confirmation failed")

    # Restore factory defaults requires BOTH password AND pin for extra safety
    if command_name == "restore_factory_defaults":
        if principal.role != "admin":
            raise HTTPException(status_code=403, detail="Only admin can restore factory defaults")
        confirm_password = str(payload.get("confirm_password", ""))
        confirm_pin = str(payload.get("confirm_pin", ""))
        password_ok = verify_secret(confirm_password, user.get("password_hash"))
        pin_ok = verify_secret(confirm_pin, user.get("action_pin_hash"))
        if not (password_ok and pin_ok):
            state.db.record_audit_event(principal.username, "restore_defaults_auth", "failure", {})
            raise HTTPException(status_code=401, detail="Restore to defaults requires both password AND PIN confirmation")
        # Take automatic snapshot before restore
        try:
            await save_settings_snapshot(principal, state)
        except Exception:
            pass
        raw_command = "PF"
        try:
            response = await state.poller.execute_command(CommandRequest(command=raw_command, payload=payload, actor=principal.username))
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        state.db.record_audit_event(principal.username, "restore_factory_defaults", "success", {"response": response})
        return {"status": "ok", "response": response, "warning": "Factory defaults restored. Settings snapshot was saved before reset."}

    allowed = WRITE_COMMANDS.get(command_name)
    raw_command = payload.get("command")

    # Check numeric commands
    numeric_spec = NUMERIC_WRITE_COMMANDS.get(command_name)
    if numeric_spec:
        try:
            value = float(payload.get("value", raw_command or ""))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid numeric value")
        if value < numeric_spec["min"] or value > numeric_spec["max"]:
            raise HTTPException(status_code=400, detail=f"Value out of range [{numeric_spec['min']}..{numeric_spec['max']}]")
        if isinstance(numeric_spec["min"], int):
            value = int(value)
        formatted = numeric_spec["format"].format(value)
        raw_command = f"{numeric_spec['prefix']}{formatted}"
    elif not allowed or raw_command not in allowed:
        state.db.record_audit_event(principal.username, "command_blocked", "failure", {"command": command_name, "payload": payload})
        raise HTTPException(status_code=400, detail="Unsupported command")

    try:
        response = await state.poller.execute_command(CommandRequest(command=raw_command, payload=payload, actor=principal.username))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    state.db.record_audit_event(principal.username, command_name, "success", {"command": raw_command, "response": response})
    return {"status": "ok", "response": response}
