from __future__ import annotations

from datetime import datetime
from typing import Any

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, generate_latest

from .thermal import metric_float, thermal_level, warning_bit_active


def _warning_active(alerts: dict[str, Any]) -> float:
    warnings = str(alerts.get("warnings") or "").strip().lower()
    if warnings in {"", "0", "none", "normal", "ok", "false"}:
        return 0.0
    return 1.0


class AppMetrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.live_metric = Gauge(
            "axpert_inverter_metric",
            "Live numeric inverter metrics from the latest poll.",
            ["metric"],
            registry=self.registry,
        )
        self.energy_total = Gauge(
            "axpert_energy_total_kwh",
            "Lifetime energy totals derived by the backend.",
            ["kind"],
            registry=self.registry,
        )
        self.status = Gauge(
            "axpert_status",
            "Backend and inverter status flags.",
            ["status"],
            registry=self.registry,
        )
        self.poll_successes = Counter(
            "axpert_poll_successes_total",
            "Successful inverter polling cycles.",
            registry=self.registry,
        )
        self.poll_failures = Counter(
            "axpert_poll_failures_total",
            "Failed inverter polling cycles.",
            registry=self.registry,
        )
        self.last_sample_unixtime = Gauge(
            "axpert_last_sample_unixtime_seconds",
            "Unix timestamp for the last sample handled by the backend.",
            registry=self.registry,
        )
        self.scan_interval = Gauge(
            "axpert_scan_interval_seconds",
            "Configured backend polling interval in seconds.",
            registry=self.registry,
        )
        self.inverter_state = Gauge(
            "axpert_inverter_state_info",
            "Current inverter state labels.",
            ["mode", "source", "model_name", "firmware_version", "machine_type"],
            registry=self.registry,
        )
        self._state_labelset: tuple[str, str, str, str, str] | None = None
        self._thermal_level = "normal"

    def update(
        self,
        snapshot: dict[str, Any],
        lifetime_totals: dict[str, float],
        *,
        scan_interval: int,
        mqtt_connected: bool,
        last_error: str | None,
    ) -> None:
        metrics = snapshot.get("metrics", {}) or {}
        alerts = snapshot.get("alerts", {}) or {}
        static_info = snapshot.get("static_info", {}) or {}

        for key, value in metrics.items():
            if isinstance(value, (int, float)):
                self.live_metric.labels(metric=key).set(float(value))

        for key, value in lifetime_totals.items():
            self.energy_total.labels(kind=key).set(float(value))

        self.status.labels(status="backend_up").set(1.0)
        self.status.labels(status="stale").set(1.0 if snapshot.get("stale") else 0.0)
        self.status.labels(status="warning_active").set(_warning_active(alerts))
        self.status.labels(status="over_temperature").set(1.0 if warning_bit_active(alerts, 9) else 0.0)
        self.status.labels(status="fan_locked").set(1.0 if warning_bit_active(alerts, 10) else 0.0)
        temperature = metric_float(metrics, "heat_sink_temperature")
        if temperature is not None:
            self._thermal_level = thermal_level(temperature, self._thermal_level)
        self.status.labels(status="thermal_warning").set(1.0 if self._thermal_level == "warning" else 0.0)
        self.status.labels(status="thermal_critical").set(1.0 if self._thermal_level == "critical" else 0.0)
        self.status.labels(status="mqtt_connected").set(1.0 if mqtt_connected else 0.0)
        self.status.labels(status="last_error_active").set(1.0 if last_error else 0.0)
        self.scan_interval.set(float(scan_interval))

        collected_at = snapshot.get("collected_at")
        if collected_at:
            self.last_sample_unixtime.set(datetime.fromisoformat(collected_at).timestamp())

        state_labels = (
            str(alerts.get("mode") or "unknown"),
            str(snapshot.get("source") or "usb"),
            str(static_info.get("model_name") or static_info.get("model_id") or "unknown"),
            str(static_info.get("firmware_version") or "unknown"),
            str(metrics.get("machine_type") or static_info.get("rated_information", {}).get("machine_type") or "unknown"),
        )
        if self._state_labelset is not None:
            self.inverter_state.remove(*self._state_labelset)
        self.inverter_state.labels(*state_labels).set(1.0)
        self._state_labelset = state_labels

    def record_poll_success(self) -> None:
        self.poll_successes.inc()

    def record_poll_failure(self) -> None:
        self.poll_failures.inc()

    def render(self) -> bytes:
        return generate_latest(self.registry)


__all__ = ["AppMetrics", "CONTENT_TYPE_LATEST"]
