from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class Settings:
    app_name: str = "Lumitrace"
    host: str = os.getenv("AXPERT_HOST", "0.0.0.0")
    port: int = int(os.getenv("AXPERT_PORT", "8000"))
    https_port: int = int(os.getenv("AXPERT_HTTPS_PORT", "8443"))
    scan_interval: int = int(os.getenv("AXPERT_SCAN_INTERVAL", "2"))
    retention_days: int = int(os.getenv("AXPERT_RETENTION_DAYS", "30"))
    data_dir: Path = Path(os.getenv("AXPERT_DATA_DIR", "./data"))
    db_path: Path = Path(os.getenv("AXPERT_DB_PATH", "./data/axpert.db"))
    tls_dir: Path = Path(os.getenv("AXPERT_TLS_DIR", "./data/tls"))
    restore_jobs_dir: Path = Path(os.getenv("AXPERT_RESTORE_JOBS_DIR", "./restore-jobs"))
    backup_upload_max_bytes: int = int(
        os.getenv("AXPERT_BACKUP_UPLOAD_MAX_BYTES", str(2 * 1024 * 1024 * 1024))
    )
    mqtt_enabled: bool = os.getenv("AXPERT_MQTT_ENABLED", "false").lower() == "true"
    mqtt_host: str = os.getenv("AXPERT_MQTT_HOST", "127.0.0.1")
    mqtt_port: int = int(os.getenv("AXPERT_MQTT_PORT", "1883"))
    mqtt_username: str = os.getenv("AXPERT_MQTT_USERNAME", "")
    mqtt_password: str = os.getenv("AXPERT_MQTT_PASSWORD", "")
    mqtt_topic_prefix: str = os.getenv("AXPERT_MQTT_PREFIX", "axpert_platform")
    mqtt_client_id: str = os.getenv("AXPERT_MQTT_CLIENT_ID", "lumitrace")
    mqtt_device_name: str = os.getenv("AXPERT_MQTT_DEVICE_NAME", "Lumitrace")
    mqtt_discovery_enabled: bool = os.getenv("AXPERT_MQTT_DISCOVERY_ENABLED", "true").lower() == "true"
    mqtt_discovery_prefix: str = os.getenv("AXPERT_MQTT_DISCOVERY_PREFIX", "homeassistant")
    mqtt_enable_commands: bool = os.getenv("AXPERT_MQTT_ENABLE_COMMANDS", "false").lower() == "true"
    allow_guest_read: bool = os.getenv("AXPERT_ALLOW_GUEST_READ", "true").lower() == "true"
    http_redirect_https: bool = os.getenv("AXPERT_HTTP_REDIRECT_HTTPS", "true").lower() == "true"
    grafana_internal_url: str = os.getenv("AXPERT_GRAFANA_INTERNAL_URL", "http://grafana:3000")
    prometheus_internal_url: str = os.getenv("AXPERT_PROMETHEUS_INTERNAL_URL", "http://prometheus:9090")
    tls_common_name: str = os.getenv("AXPERT_TLS_COMMON_NAME", "axpert.local")
    bootstrap_admin_username: str = os.getenv("AXPERT_BOOTSTRAP_ADMIN_USERNAME", "admin")
    bootstrap_admin_password: str = os.getenv("AXPERT_BOOTSTRAP_ADMIN_PASSWORD", "admin")
    bootstrap_admin_pin: str = os.getenv("AXPERT_BOOTSTRAP_ADMIN_PIN", "1234")
    inverter_driver: str = os.getenv("AXPERT_INVERTER_DRIVER", "axpert_usb")
    inverter_model: str = os.getenv("AXPERT_INVERTER_MODEL", "axpert_axpert_usb")
    inverter_serial_port: str = os.getenv("AXPERT_INVERTER_SERIAL_PORT", "/dev/ttyUSB0")
    inverter_baud_rate: int = int(os.getenv("AXPERT_INVERTER_BAUD_RATE", "9600"))
    inverter_slave_id: int = int(os.getenv("AXPERT_INVERTER_SLAVE_ID", "1"))
    inverter_tcp_host: str = os.getenv("AXPERT_INVERTER_TCP_HOST", "127.0.0.1")
    inverter_tcp_port: int = int(os.getenv("AXPERT_INVERTER_TCP_PORT", "8899"))
    inverter_tcp_protocol: str = os.getenv("AXPERT_INVERTER_TCP_PROTOCOL", "auto")
    inverter_timeout_seconds: float = float(os.getenv("AXPERT_INVERTER_TIMEOUT_SECONDS", "3.0"))
    inverter_max_register_batch: int = int(os.getenv("AXPERT_INVERTER_MAX_REGISTER_BATCH", "32"))

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.tls_dir.mkdir(parents=True, exist_ok=True)
        self.restore_jobs_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
