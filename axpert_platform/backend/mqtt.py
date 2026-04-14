from __future__ import annotations

import json
import logging
from typing import Any

from .config import Settings

_LOGGER = logging.getLogger(__name__)

try:
    import paho.mqtt.client as mqtt
except Exception:  # pragma: no cover
    mqtt = None


class MqttPublisher:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = None
        self.enabled = settings.mqtt_enabled and mqtt is not None

    def connect(self) -> None:
        if not self.enabled:
            return
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if self.settings.mqtt_username:
            self.client.username_pw_set(self.settings.mqtt_username, self.settings.mqtt_password)
        self.client.connect(self.settings.mqtt_host, self.settings.mqtt_port, 30)
        self.client.loop_start()

    def disconnect(self) -> None:
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()

    def publish_snapshot(self, snapshot: dict[str, Any]) -> None:
        if not self.client:
            return
        prefix = self.settings.mqtt_topic_prefix.rstrip("/")
        self.client.publish(f"{prefix}/status", "online", retain=True)
        self.client.publish(f"{prefix}/state/current", json.dumps(snapshot), retain=False)
        metrics = snapshot.get("metrics", {})
        alerts = snapshot.get("alerts", {})
        for key, value in metrics.items():
            self.client.publish(f"{prefix}/metrics/{key}", value, retain=True)
        for key, value in alerts.items():
            self.client.publish(f"{prefix}/alerts/{key}", value or "", retain=True)

    def publish_home_assistant_discovery(self, metrics: dict[str, Any]) -> None:
        if not self.client:
            return
        prefix = self.settings.mqtt_topic_prefix.rstrip("/")
        device = {
            "identifiers": ["axpert-platform"],
            "name": "Axpert Platform",
            "manufacturer": "Voltronic / EASUN clone",
            "model": "Axpert-compatible inverter",
        }
        units = {
            "grid_voltage": ("V", "voltage"),
            "grid_frequency": ("Hz", "frequency"),
            "ac_output_active_power": ("W", "power"),
            "battery_voltage": ("V", "voltage"),
            "battery_capacity": ("%", "battery"),
            "pv_power": ("W", "power"),
            "grid_power": ("W", "power"),
        }
        for key in metrics:
            unit, device_class = units.get(key, ("", None))
            payload = {
                "name": key.replace("_", " ").title(),
                "unique_id": f"axpert_platform_{key}",
                "state_topic": f"{prefix}/metrics/{key}",
                "availability_topic": f"{prefix}/status",
                "payload_available": "online",
                "payload_not_available": "offline",
                "device": device,
            }
            if unit:
                payload["unit_of_measurement"] = unit
            if device_class:
                payload["device_class"] = device_class
            topic = f"homeassistant/sensor/axpert_platform/{key}/config"
            self.client.publish(topic, json.dumps(payload), retain=True)
        _LOGGER.info("Published Home Assistant discovery for %s metrics", len(metrics))
