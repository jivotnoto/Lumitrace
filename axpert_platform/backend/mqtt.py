from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from .config import Settings

_LOGGER = logging.getLogger(__name__)

try:
    import paho.mqtt.client as mqtt
except Exception:  # pragma: no cover
    mqtt = None


SENSOR_DEFINITIONS = [
    {"entity_id": "grid_voltage", "name": "Grid Voltage", "state_key": "grid_voltage", "unit": "V", "device_class": "voltage", "state_class": "measurement"},
    {"entity_id": "grid_frequency", "name": "Grid Frequency", "state_key": "grid_frequency", "unit": "Hz", "device_class": "frequency", "state_class": "measurement"},
    {"entity_id": "ac_output_voltage", "name": "AC Output Voltage", "state_key": "ac_output_voltage", "unit": "V", "device_class": "voltage", "state_class": "measurement"},
    {"entity_id": "ac_output_frequency", "name": "AC Output Frequency", "state_key": "ac_output_frequency", "unit": "Hz", "device_class": "frequency", "state_class": "measurement"},
    {"entity_id": "load_power", "name": "Load Power", "state_key": "ac_output_active_power", "unit": "W", "device_class": "power", "state_class": "measurement"},
    {"entity_id": "load_apparent_power", "name": "Load Apparent Power", "state_key": "ac_output_apparent_power", "unit": "VA", "state_class": "measurement"},
    {"entity_id": "output_load_percent", "name": "Output Load Percent", "state_key": "output_load_percent", "unit": "%", "state_class": "measurement"},
    {"entity_id": "battery_voltage", "name": "Battery Voltage", "state_key": "battery_voltage", "unit": "V", "device_class": "voltage", "state_class": "measurement"},
    {"entity_id": "battery_capacity", "name": "Battery Capacity", "state_key": "battery_capacity", "unit": "%", "device_class": "battery", "state_class": "measurement"},
    {"entity_id": "battery_charge_current", "name": "Battery Charge Current", "state_key": "battery_charging_current", "unit": "A", "device_class": "current", "state_class": "measurement"},
    {"entity_id": "battery_discharge_current", "name": "Battery Discharge Current", "state_key": "battery_discharge_current", "unit": "A", "device_class": "current", "state_class": "measurement"},
    {"entity_id": "pv_voltage", "name": "PV Input Voltage", "state_key": "pv_input_voltage", "unit": "V", "device_class": "voltage", "state_class": "measurement"},
    {"entity_id": "pv_current", "name": "PV Input Current", "state_key": "pv_input_current", "unit": "A", "device_class": "current", "state_class": "measurement"},
    {"entity_id": "pv_power", "name": "PV Power", "state_key": "pv_power", "unit": "W", "device_class": "power", "state_class": "measurement"},
    {"entity_id": "grid_power", "name": "Grid Power", "state_key": "grid_power", "unit": "W", "device_class": "power", "state_class": "measurement"},
    {"entity_id": "grid_current", "name": "Grid Current", "state_key": "grid_current", "unit": "A", "device_class": "current", "state_class": "measurement"},
    {"entity_id": "output_current", "name": "Output Current", "state_key": "output_current", "unit": "A", "device_class": "current", "state_class": "measurement"},
    {"entity_id": "reactive_power", "name": "Reactive Power", "state_key": "reactive_power", "unit": "var", "state_class": "measurement"},
    {"entity_id": "power_factor", "name": "Power Factor", "state_key": "power_factor", "state_class": "measurement"},
    {"entity_id": "heat_sink_temperature", "name": "Heat Sink Temperature", "state_key": "heat_sink_temperature", "unit": "°C", "device_class": "temperature", "state_class": "measurement"},
    {"entity_id": "battery_cutoff_voltage", "name": "Battery Cutoff Voltage", "state_key": "battery_cutoff_voltage", "unit": "V", "device_class": "voltage", "entity_category": "diagnostic"},
    {"entity_id": "battery_bulk_voltage", "name": "Battery Bulk Voltage", "state_key": "battery_bulk_voltage", "unit": "V", "device_class": "voltage", "entity_category": "diagnostic"},
    {"entity_id": "battery_float_voltage", "name": "Battery Float Voltage", "state_key": "battery_float_voltage", "unit": "V", "device_class": "voltage", "entity_category": "diagnostic"},
    {"entity_id": "max_ac_charging_current", "name": "Max AC Charging Current", "state_key": "max_ac_charging_current", "unit": "A", "entity_category": "diagnostic"},
    {"entity_id": "max_charging_current", "name": "Max Charging Current", "state_key": "max_charging_current", "unit": "A", "entity_category": "diagnostic"},
    {"entity_id": "mode", "name": "Inverter Mode", "state_key": "mode"},
    {"entity_id": "warnings", "name": "Warnings", "state_key": "warnings", "entity_category": "diagnostic"},
    {"entity_id": "model_name", "name": "Model Name", "state_key": "model_name", "entity_category": "diagnostic"},
    {"entity_id": "firmware_version", "name": "Firmware Version", "state_key": "firmware_version", "entity_category": "diagnostic"},
    {"entity_id": "machine_type", "name": "Machine Type", "state_key": "machine_type", "entity_category": "diagnostic"},
    {"entity_id": "last_error", "name": "Last Polling Error", "state_key": "last_error", "entity_category": "diagnostic"},
    {"entity_id": "scan_interval", "name": "Polling Interval", "state_key": "scan_interval", "unit": "s", "entity_category": "diagnostic"},
    {"entity_id": "source", "name": "Data Source", "state_key": "source", "entity_category": "diagnostic"},
    {"entity_id": "total_pv_produced", "name": "Total PV Produced", "state_key": "lifetime_pv_produced_kwh", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    {"entity_id": "total_load_consumed", "name": "Total Load Consumed", "state_key": "lifetime_load_consumed_kwh", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    {"entity_id": "total_grid_imported", "name": "Total Grid Imported", "state_key": "lifetime_grid_imported_kwh", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    {"entity_id": "total_battery_charged", "name": "Total Battery Charged", "state_key": "lifetime_battery_charge_kwh", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    {"entity_id": "total_battery_discharged", "name": "Total Battery Discharged", "state_key": "lifetime_battery_discharge_kwh", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
]

BINARY_SENSOR_DEFINITIONS = [
    {"entity_id": "data_stale", "name": "Data Stale", "state_key": "stale", "device_class": "problem"},
    {"entity_id": "warning_active", "name": "Warning Active", "state_key": "warning_active", "device_class": "problem"},
]


def _normalise_warning(value: Any) -> str:
    text = str(value or "").strip()
    return text or "none"


class MqttPublisher:
    def __init__(self, settings: Settings, inverter_setting_options: dict[str, list[dict[str, Any]]] | None = None):
        self.settings = settings
        self.client = None
        self.enabled = settings.mqtt_enabled and mqtt is not None
        self._connected = False
        self._discovery_published = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._command_handler: Callable[[str, str], Awaitable[dict[str, Any] | None]] | None = None
        self._last_snapshot: dict[str, Any] | None = None
        self._last_lifetime_totals: dict[str, float] = {}
        self._last_system_status: dict[str, Any] = {}
        self._inverter_setting_options = inverter_setting_options or {}

    def set_command_handler(self, handler: Callable[[str, str], Awaitable[dict[str, Any] | None]]) -> None:
        self._command_handler = handler

    def connect(self) -> None:
        if not self.enabled:
            return
        self._loop = asyncio.get_running_loop()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.settings.mqtt_client_id)
        self.client.enable_logger(_LOGGER)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.will_set(f"{self._topic_prefix()}/status", "offline", retain=True)
        if self.settings.mqtt_username:
            self.client.username_pw_set(self.settings.mqtt_username, self.settings.mqtt_password)
        self.client.connect(self.settings.mqtt_host, self.settings.mqtt_port, 30)
        self.client.loop_start()

    def disconnect(self) -> None:
        if self.client:
            try:
                self.client.publish(f"{self._topic_prefix()}/status", "offline", retain=True)
            except Exception:  # pragma: no cover
                pass
            self.client.loop_stop()
            self.client.disconnect()

    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        self._connected = True
        self._discovery_published = False
        client.publish(f"{self._topic_prefix()}/status", "online", retain=True)
        if self.settings.mqtt_enable_commands:
            for setting_key in self._inverter_setting_options:
                client.subscribe(f"{self._topic_prefix()}/command/{setting_key}/set")
        if self._last_snapshot:
            self.publish_snapshot(self._last_snapshot, self._last_lifetime_totals, self._last_system_status)

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        self._connected = False

    def _on_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        if not (self._command_handler and self._loop and self.settings.mqtt_enable_commands):
            return
        topic = msg.topic or ""
        prefix = f"{self._topic_prefix()}/command/"
        if not topic.startswith(prefix) or not topic.endswith("/set"):
            return
        setting_key = topic[len(prefix):-4]
        payload = msg.payload.decode("utf8").strip()
        future = asyncio.run_coroutine_threadsafe(self._command_handler(setting_key, payload), self._loop)
        future.add_done_callback(lambda completed: self._log_command_result(setting_key, payload, completed))

    def _log_command_result(self, setting_key: str, payload: str, future: Any) -> None:
        try:
            result = future.result()
            _LOGGER.info("Applied MQTT command for %s with payload %s: %s", setting_key, payload, result)
        except Exception as exc:  # pragma: no cover
            _LOGGER.exception("MQTT command for %s failed: %s", setting_key, exc)

    def publish_snapshot(
        self,
        snapshot: dict[str, Any],
        lifetime_totals: dict[str, float] | None = None,
        system_status: dict[str, Any] | None = None,
    ) -> None:
        if not self.client:
            return
        self._last_snapshot = snapshot
        self._last_lifetime_totals = lifetime_totals or {}
        self._last_system_status = system_status or {}
        self.publish_home_assistant_discovery()
        prefix = self._topic_prefix()
        self.client.publish(f"{prefix}/status", "online", retain=True)
        self.client.publish(f"{prefix}/state/current", json.dumps(snapshot), retain=False)
        state_map = self._build_state_map(snapshot, self._last_lifetime_totals, self._last_system_status)
        for key, value in state_map.items():
            self.client.publish(f"{prefix}/state/{key}", value, retain=True)

    def publish_home_assistant_discovery(self) -> None:
        if not self.client or self._discovery_published or not self.settings.mqtt_discovery_enabled:
            return
        device = self._device_descriptor()
        prefix = self._topic_prefix()
        discovery_prefix = self.settings.mqtt_discovery_prefix.rstrip("/")

        for definition in SENSOR_DEFINITIONS:
            payload = {
                "name": definition["name"],
                "unique_id": f"axpert_platform_{definition['entity_id']}",
                "object_id": f"axpert_platform_{definition['entity_id']}",
                "state_topic": f"{prefix}/state/{definition['state_key']}",
                "availability_topic": f"{prefix}/status",
                "payload_available": "online",
                "payload_not_available": "offline",
                "device": device,
            }
            if definition.get("unit"):
                payload["unit_of_measurement"] = definition["unit"]
            if definition.get("device_class"):
                payload["device_class"] = definition["device_class"]
            if definition.get("state_class"):
                payload["state_class"] = definition["state_class"]
            if definition.get("entity_category"):
                payload["entity_category"] = definition["entity_category"]
            topic = f"{discovery_prefix}/sensor/axpert_platform/{definition['entity_id']}/config"
            self.client.publish(topic, json.dumps(payload), retain=True)

        for definition in BINARY_SENSOR_DEFINITIONS:
            payload = {
                "name": definition["name"],
                "unique_id": f"axpert_platform_{definition['entity_id']}",
                "object_id": f"axpert_platform_{definition['entity_id']}",
                "state_topic": f"{prefix}/state/{definition['state_key']}",
                "availability_topic": f"{prefix}/status",
                "payload_available": "online",
                "payload_not_available": "offline",
                "payload_on": "ON",
                "payload_off": "OFF",
                "device": device,
            }
            if definition.get("device_class"):
                payload["device_class"] = definition["device_class"]
            topic = f"{discovery_prefix}/binary_sensor/axpert_platform/{definition['entity_id']}/config"
            self.client.publish(topic, json.dumps(payload), retain=True)

        if self.settings.mqtt_enable_commands:
            for setting_key, options in self._inverter_setting_options.items():
                payload = {
                    "name": setting_key.replace("_", " ").title(),
                    "unique_id": f"axpert_platform_select_{setting_key}",
                    "object_id": f"axpert_platform_select_{setting_key}",
                    "state_topic": f"{prefix}/state/select_{setting_key}",
                    "command_topic": f"{prefix}/command/{setting_key}/set",
                    "availability_topic": f"{prefix}/status",
                    "payload_available": "online",
                    "payload_not_available": "offline",
                    "options": [item["label"] for item in options],
                    "device": device,
                    "entity_category": "config",
                }
                topic = f"{discovery_prefix}/select/axpert_platform/{setting_key}/config"
                self.client.publish(topic, json.dumps(payload), retain=True)

        self._discovery_published = True
        _LOGGER.info("Published Home Assistant MQTT discovery for Axpert Platform")

    def _topic_prefix(self) -> str:
        return self.settings.mqtt_topic_prefix.rstrip("/")

    def _device_descriptor(self) -> dict[str, Any]:
        snapshot = self._last_snapshot or {}
        static_info = snapshot.get("static_info", {}) or {}
        return {
            "identifiers": ["axpert-platform"],
            "name": self.settings.mqtt_device_name,
            "manufacturer": "Voltronic / EASUN clone",
            "model": static_info.get("model_name") or "Axpert-compatible inverter",
            "sw_version": static_info.get("firmware_version") or "unknown",
        }

    def _build_state_map(
        self,
        snapshot: dict[str, Any],
        lifetime_totals: dict[str, float],
        system_status: dict[str, Any],
    ) -> dict[str, str]:
        metrics = snapshot.get("metrics", {}) or {}
        alerts = snapshot.get("alerts", {}) or {}
        static_info = snapshot.get("static_info", {}) or {}
        rated = static_info.get("rated_information", {}) or {}

        state_map: dict[str, Any] = {**metrics}
        state_map["mode"] = alerts.get("mode") or "unknown"
        state_map["warnings"] = _normalise_warning(alerts.get("warnings"))
        state_map["model_name"] = static_info.get("model_name") or static_info.get("model_id") or "unknown"
        state_map["firmware_version"] = static_info.get("firmware_version") or "unknown"
        state_map["machine_type"] = metrics.get("machine_type") or rated.get("machine_type") or "unknown"
        state_map["last_error"] = system_status.get("last_error") or ""
        state_map["scan_interval"] = system_status.get("scan_interval") or self.settings.scan_interval
        state_map["source"] = snapshot.get("source") or "usb"
        state_map["stale"] = "ON" if snapshot.get("stale") else "OFF"
        warning_text = state_map["warnings"]
        state_map["warning_active"] = "OFF" if warning_text in {"", "none", "0", "normal"} else "ON"
        for key, value in lifetime_totals.items():
            state_map[f"lifetime_{key}_kwh"] = value

        for setting_key, options in self._inverter_setting_options.items():
            raw_value = rated.get(setting_key, metrics.get(setting_key))
            label = self._label_for_setting_value(setting_key, raw_value)
            state_map[f"select_{setting_key}"] = label or ""

        return {key: self._stringify(value) for key, value in state_map.items()}

    def _label_for_setting_value(self, setting_key: str, raw_value: Any) -> str | None:
        if raw_value is None:
            return None
        raw_text = str(raw_value)
        for option in self._inverter_setting_options.get(setting_key, []):
            if raw_text == str(option.get("value")) or raw_text == str(option.get("command")):
                return str(option["label"])
        return raw_text

    @staticmethod
    def _stringify(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return "ON" if value else "OFF"
        if isinstance(value, float):
            return str(round(value, 3))
        return str(value)
