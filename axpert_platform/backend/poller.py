from __future__ import annotations

import asyncio
import json
import logging
import statistics
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from axpert_platform.core.client import AxpertClient
from axpert_platform.core.models import CommandRequest, InverterSnapshot

from .db import Database
from .metrics import AppMetrics
from .mqtt import MqttPublisher

_LOGGER = logging.getLogger(__name__)
DEFAULT_LOCAL_TIMEZONE = "Europe/Sofia"


def utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


class PollingService:

    QPIWS_LABELS = [
        "Reserved", "Inverter fault", "Bus over-voltage", "Bus under-voltage",
        "Bus soft-fail", "Grid power lost", "OPV short", "Inverter voltage too low",
        "Inverter voltage too high", "Over temperature", "Fan locked",
        "Battery voltage high", "Battery low alarm", "Reserved",
        "Battery under shutdown", "Reserved", "Overload", "EEPROM fault",
        "Inverter over-current", "Inverter soft-fail", "Self-test fail",
        "OP DC voltage over", "Battery open", "Current sensor fail",
        "Battery voltage dip", "Power limit", "PV voltage high",
        "MPPT overload fault", "MPPT overload warning",
        "Battery too low to charge", "Reserved", "Reserved",
    ]

    MODE_LABELS = {
        "P": "Power On", "S": "Standby", "L": "Utility / Line",
        "B": "Battery", "F": "Fault", "H": "Power Saving",
    }

    LOW_BATTERY_THRESHOLD = 20
    LOW_BATTERY_RESET = 24

    QPIWS_INFO_BITS = {24, 5}  # bits that are usually transient / informational

    QPIWS_DETAILS = {
        1: "Inverter internal fault detected. Check inverter status panel.",
        2: "DC bus voltage exceeded safe limit.",
        3: "DC bus voltage dropped below minimum.",
        4: "DC bus soft start failed.",
        5: "Grid / utility power not detected. Common during intentional off-grid operation or brief outages.",
        6: "Output short circuit detected on inverter output.",
        7: "Inverter output voltage dropped below minimum.",
        8: "Inverter output voltage exceeded maximum.",
        9: "Inverter heat sink temperature too high. Check ventilation and fan.",
        10: "Cooling fan is not spinning. Check for obstructions or fan failure.",
        11: "Battery voltage exceeded the high threshold.",
        12: "Battery voltage dropped to the low alarm level.",
        14: "Battery voltage critically low — inverter will shut down to protect the battery.",
        16: "Load exceeds inverter rated capacity. Reduce load immediately.",
        17: "EEPROM configuration memory error.",
        18: "Inverter output current exceeded safe limit.",
        19: "Inverter soft-start failed.",
        20: "Inverter self-test did not pass.",
        21: "Output DC voltage exceeded safe limit.",
        22: "Battery not detected — check battery connections.",
        23: "Current sensor malfunction.",
        24: "Battery voltage dipped briefly. Usually caused by high discharge current, rapid load changes, or intermittent PV/cloud transitions. Not an actual short circuit.",
        25: "Output power limit reached.",
        26: "PV input voltage exceeded maximum.",
        27: "MPPT charger overload fault.",
        28: "MPPT charger overload warning.",
        29: "Battery voltage too low to accept charge.",
    }

    def __init__(self, client: AxpertClient, db: Database, mqtt: MqttPublisher, metrics: AppMetrics, scan_interval: int):
        self.client = client
        self.db = db
        self.mqtt = mqtt
        self.metrics = metrics
        self.scan_interval = scan_interval
        self.latest_snapshot: dict[str, Any] | None = None
        self.last_error: str | None = None
        self._task: asyncio.Task | None = None
        self._subscribers: set[asyncio.Queue] = set()
        self._mqtt_disconnect_since: datetime | None = None
        self._prev_mode: str | None = None
        self._prev_warning_bits: set[int] = set()
        self._low_battery_active: bool = False

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="axpert-poller")

    def set_scan_interval(self, seconds: int) -> None:
        self.scan_interval = max(1, int(seconds))

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def _run(self) -> None:
        while True:
            try:
                snapshot = await asyncio.to_thread(self.client.read_snapshot)
                payload = snapshot.to_dict()
                self.latest_snapshot = payload
                self.last_error = None
                self.db.store_sample(
                    collected_at=payload["collected_at"],
                    metrics=payload["metrics"],
                    alerts=payload["alerts"],
                    stale=payload["stale"],
                )
                self._evaluate_alert_events(payload)
                self._update_daily_aggregate()
                lifetime_totals = self.get_lifetime_totals()
                system_status = {
                    "scan_interval": self.scan_interval,
                    "last_error": self.last_error,
                }
                self.mqtt.publish_home_assistant_discovery()
                self.mqtt.publish_snapshot(payload, lifetime_totals, system_status)
                self.metrics.record_poll_success()
                self.metrics.update(
                    payload,
                    lifetime_totals,
                    scan_interval=self.scan_interval,
                    mqtt_connected=self.mqtt.public_config().get("mqtt_connected", False),
                    last_error=self.last_error,
                )
                await self._broadcast(payload)
            except Exception as exc:
                self.last_error = str(exc)
                _LOGGER.exception("Polling inverter failed: %s", exc)
                stale_payload = self._build_stale_payload(str(exc))
                self.latest_snapshot = stale_payload
                self.db.store_sample(
                    collected_at=stale_payload["collected_at"],
                    metrics=stale_payload["metrics"],
                    alerts=stale_payload["alerts"],
                    stale=True,
                )
                lifetime_totals = self.get_lifetime_totals()
                system_status = {
                    "scan_interval": self.scan_interval,
                    "last_error": self.last_error,
                }
                self.mqtt.publish_home_assistant_discovery()
                self.mqtt.publish_snapshot(stale_payload, lifetime_totals, system_status)
                self.metrics.record_poll_failure()
                self.metrics.update(
                    stale_payload,
                    lifetime_totals,
                    scan_interval=self.scan_interval,
                    mqtt_connected=self.mqtt.public_config().get("mqtt_connected", False),
                    last_error=self.last_error,
                )
                await self._broadcast(stale_payload)
            self._mqtt_watchdog()
            await asyncio.sleep(self.scan_interval)

    def _mqtt_watchdog(self) -> None:
        """Reconnect MQTT if disconnected for more than 30 seconds."""
        if not self.mqtt.enabled:
            self._mqtt_disconnect_since = None
            return
        connected = self.mqtt.public_config().get("mqtt_connected", False)
        if connected:
            self._mqtt_disconnect_since = None
            return
        now = utc_now()
        if self._mqtt_disconnect_since is None:
            self._mqtt_disconnect_since = now
            return
        elapsed = (now - self._mqtt_disconnect_since).total_seconds()
        if elapsed >= 30:
            _LOGGER.warning("MQTT disconnected for %.0fs, attempting reconnect", elapsed)
            try:
                self.mqtt.disconnect()
                self.mqtt.connect()
                self._mqtt_disconnect_since = None
            except Exception as exc:
                _LOGGER.warning("MQTT reconnect failed: %s", exc)

    def _build_stale_payload(self, error: str) -> dict[str, Any]:
        previous = self.latest_snapshot or InverterSnapshot(stale=True).to_dict()
        previous["collected_at"] = utc_now().isoformat()
        previous["stale"] = True
        previous.setdefault("alerts", {})
        previous["alerts"]["error"] = error
        return previous

    # ── Persistent alert event detection ───────────────────────

    def _evaluate_alert_events(self, payload: dict[str, Any]) -> None:
        try:
            alerts = payload.get("alerts") or {}
            metrics = payload.get("metrics") or {}

            # --- QPIWS warning bits ---
            warnings_str = str(alerts.get("warnings", ""))
            active_bits: set[int] = set()
            for i, ch in enumerate(warnings_str):
                if ch == "1" and i < len(self.QPIWS_LABELS) and not self.QPIWS_LABELS[i].startswith("Reserved"):
                    active_bits.add(i)

            new_warnings = active_bits - self._prev_warning_bits
            cleared_warnings = self._prev_warning_bits - active_bits

            for bit in new_warnings:
                label = self.QPIWS_LABELS[bit]
                detail = self.QPIWS_DETAILS.get(bit, f"Inverter warning active: {label}")
                severity = "info" if bit in self.QPIWS_INFO_BITS else "error" if bit in (1, 9, 14, 16, 18) else "warn"
                self.db.insert_alert_event(
                    kind=f"qpiws_bit_{bit}",
                    title=label,
                    detail=detail,
                    severity=severity,
                )
            for bit in cleared_warnings:
                self.db.resolve_alert_event(f"qpiws_bit_{bit}")

            self._prev_warning_bits = active_bits

            # --- Operating mode transitions ---
            mode = str(alerts.get("mode", "")).strip().upper()
            if mode and mode != self._prev_mode:
                mode_label = self.MODE_LABELS.get(mode, f"Mode {mode}")
                if mode == "B":
                    self.db.insert_alert_event(
                        kind="mode_battery",
                        title="Switched to battery",
                        detail=f"Inverter entered {mode_label} mode.",
                        severity="warn",
                    )
                    self.db.resolve_alert_event("mode_utility")
                elif mode == "F":
                    self.db.insert_alert_event(
                        kind="mode_fault",
                        title="Fault mode detected",
                        detail="Inverter reported fault mode. Check warnings immediately.",
                        severity="error",
                    )
                elif mode == "L" and self._prev_mode == "B":
                    self.db.resolve_alert_event("mode_battery")
                    self.db.insert_alert_event(
                        kind="mode_utility",
                        title="Returned to utility",
                        detail=f"Inverter returned to {mode_label} mode.",
                        severity="info",
                    )
                if mode != "F":
                    self.db.resolve_alert_event("mode_fault")
                self._prev_mode = mode
            elif mode:
                self._prev_mode = mode

            # --- Battery SOC ---
            soc = metrics.get("battery_capacity")
            if soc is not None:
                soc = float(soc)
                discharge = float(metrics.get("battery_discharge_current", 0))
                if soc <= self.LOW_BATTERY_THRESHOLD and discharge >= 2 and not self._low_battery_active:
                    self._low_battery_active = True
                    self.db.insert_alert_event(
                        kind="battery_low",
                        title="Battery low",
                        detail=f"Battery dropped to {soc:.0f}% while discharging.",
                        severity="warn",
                    )
                elif soc > self.LOW_BATTERY_RESET and self._low_battery_active:
                    self._low_battery_active = False
                    self.db.resolve_alert_event("battery_low")
                    self.db.insert_alert_event(
                        kind="battery_recovered",
                        title="Battery recovered",
                        detail=f"Battery climbed back to {soc:.0f}% SOC.",
                        severity="info",
                    )

        except Exception as exc:
            _LOGGER.warning("Alert event evaluation failed: %s", exc)

    async def _broadcast(self, payload: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            await queue.put(payload)

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers.add(queue)
        if self.latest_snapshot:
            queue.put_nowait(self.latest_snapshot)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def get_history(self, hours: int = 24) -> list[dict[str, Any]]:
        return self.db.get_recent_samples(utc_now() - timedelta(hours=hours))

    def get_statistics(self, hours: int = 24) -> dict[str, Any]:
        history = self.get_history(hours=hours)
        if not history:
            return {"window_hours": hours, "metrics": {}, "daily": self.db.get_daily_aggregates()}
        series: dict[str, list[float]] = defaultdict(list)
        for sample in history:
            for key, value in sample["metrics"].items():
                if isinstance(value, (int, float)):
                    series[key].append(float(value))
        metric_stats = {}
        for key, values in series.items():
            metric_stats[key] = {
                "min": min(values),
                "max": max(values),
                "avg": round(statistics.fmean(values), 2),
            }
        return {"window_hours": hours, "metrics": metric_stats, "daily": self.db.get_daily_aggregates()}

    def get_statistics_view(
        self,
        period: str = "daily",
        points: int = 30,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> dict[str, Any]:
        points = max(1, min(int(points), 366))
        self._backfill_daily_aggregate_keys({"pv_total_power_avg", "pv2_power_avg"})
        daily_rows = self.db.get_daily_aggregates()
        use_date_range = bool(date_from or date_to)
        if use_date_range:
            from_d = date.fromisoformat(date_from) if date_from else None
            to_d = date.fromisoformat(date_to) if date_to else None
            daily_rows = [
                row for row in daily_rows
                if (from_d is None or date.fromisoformat(row["bucket_date"]) >= from_d)
                and (to_d is None or date.fromisoformat(row["bucket_date"]) <= to_d)
            ]
            period = "daily"
        grouped = self._group_daily_aggregates(daily_rows, period=period)
        selected = grouped if use_date_range else grouped[-points:]

        totals = {
            "pv_produced": round(sum(float(item["stats"].get("pv_produced_kwh", 0) or 0) for item in selected), 3),
            "load_consumed": round(sum(float(item["stats"].get("load_consumed_kwh", 0) or 0) for item in selected), 3),
            "grid_imported": round(sum(float(item["stats"].get("grid_imported_kwh", 0) or 0) for item in selected), 3),
            "battery_charge": round(sum(float(item["stats"].get("battery_charge_kwh", 0) or 0) for item in selected), 3),
            "battery_discharge": round(sum(float(item["stats"].get("battery_discharge_kwh", 0) or 0) for item in selected), 3),
        }

        metric_stats = {
            "pv_total_power_avg": self._series_summary(selected, "pv_total_power_avg"),
            "pv_power_avg": self._series_summary(selected, "pv_power_avg"),
            "pv2_power_avg": self._series_summary(selected, "pv2_power_avg"),
            "load_power_avg": self._series_summary(selected, "load_power_avg"),
            "grid_power_avg": self._series_summary(selected, "grid_power_avg"),
            "battery_soc_avg": self._series_summary(selected, "battery_capacity_avg"),
            "battery_voltage_avg": self._series_summary(selected, "battery_voltage_avg"),
            "temperature_avg": self._series_summary(selected, "heat_sink_temperature_avg"),
        }

        return {
            "period": period,
            "points": points,
            "buckets": selected,
            "totals": totals,
            "metrics": {key: value for key, value in metric_stats.items() if value is not None},
        }

    def get_totals(self, hours: int = 24) -> dict[str, Any]:
        history = self.get_history(hours=hours)
        return {"window_hours": hours, "energy_kwh": self._integrate_energy(history)}

    def get_today_totals(self) -> dict[str, Any]:
        bucket, day_start_utc, day_start_local, timezone_name = self._local_day_bounds()
        history = self.db.get_recent_samples(day_start_utc)
        return {
            "period": "today",
            "bucket_date": bucket,
            "timezone": timezone_name,
            "day_start": day_start_utc.isoformat(),
            "day_start_local": day_start_local.isoformat(),
            "energy_kwh": self._integrate_energy(history),
        }

    def get_lifetime_totals(self) -> dict[str, float]:
        totals = {
            "pv_produced": 0.0,
            "load_consumed": 0.0,
            "grid_imported": 0.0,
            "battery_charge": 0.0,
            "battery_discharge": 0.0,
        }
        for row in self.db.get_daily_aggregates():
            stats = row.get("stats", {})
            totals["pv_produced"] += float(stats.get("pv_produced_kwh", 0) or 0)
            totals["load_consumed"] += float(stats.get("load_consumed_kwh", 0) or 0)
            totals["grid_imported"] += float(stats.get("grid_imported_kwh", 0) or 0)
            totals["battery_charge"] += float(stats.get("battery_charge_kwh", 0) or 0)
            totals["battery_discharge"] += float(stats.get("battery_discharge_kwh", 0) or 0)
        return {key: round(value, 3) for key, value in totals.items()}

    def get_dashboard_summary(self) -> dict[str, Any]:
        stats = self.get_statistics()
        totals = self.get_today_totals()
        lifetime_totals = self.get_lifetime_totals()
        latest = self.latest_snapshot or self.db.get_latest_sample() or {}
        metrics = latest.get("metrics", {})
        return {
            "scan_interval": self.scan_interval,
            "latest": latest,
            "kpis": {
                "pv_power": metrics.get("pv_power"),
                "load_power": metrics.get("ac_output_active_power"),
                "battery_voltage": metrics.get("battery_voltage"),
                "battery_capacity": metrics.get("battery_capacity"),
                "grid_power": metrics.get("grid_power"),
                "today_samples": stats.get("daily", [{}])[-1].get("stats", {}).get("sample_count", 0) if stats.get("daily") else 0,
            },
            "totals": totals["energy_kwh"],
            "lifetime_totals": lifetime_totals,
        }

    def _update_daily_aggregate(self) -> None:
        bucket, day_start_utc, _, _ = self._local_day_bounds()
        history = self.db.get_recent_samples(day_start_utc)
        stats = self._build_daily_stats(history)
        if not stats:
            return
        self.db.upsert_daily_aggregate(bucket, stats)

    def _build_daily_stats(self, history: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not history:
            return None
        pv_total_samples = [float(item["metrics"].get("pv_total_power", 0) or 0) for item in history]
        pv_samples = [float(item["metrics"].get("pv_power", 0) or 0) for item in history]
        pv2_samples = [float(item["metrics"].get("pv2_power", 0) or 0) for item in history]
        load_samples = [float(item["metrics"].get("ac_output_active_power", 0) or 0) for item in history]
        grid_samples = [float(item["metrics"].get("grid_power", 0) or 0) for item in history]
        battery_soc_samples = [float(item["metrics"].get("battery_capacity", 0) or 0) for item in history]
        battery_voltage_samples = [float(item["metrics"].get("battery_voltage", 0) or 0) for item in history]
        temp_samples = [float(item["metrics"].get("heat_sink_temperature", 0) or 0) for item in history]
        energy = self._integrate_energy(history)
        return {
            "pv_total_power_avg": round(statistics.fmean(pv_total_samples), 2) if pv_total_samples else 0.0,
            "pv_power_avg": round(statistics.fmean(pv_samples), 2) if pv_samples else 0.0,
            "pv2_power_avg": round(statistics.fmean(pv2_samples), 2) if pv2_samples else 0.0,
            "load_power_avg": round(statistics.fmean(load_samples), 2) if load_samples else 0.0,
            "grid_power_avg": round(statistics.fmean(grid_samples), 2) if grid_samples else 0.0,
            "battery_capacity_avg": round(statistics.fmean(battery_soc_samples), 2) if battery_soc_samples else 0.0,
            "battery_voltage_avg": round(statistics.fmean(battery_voltage_samples), 2) if battery_voltage_samples else 0.0,
            "heat_sink_temperature_avg": round(statistics.fmean(temp_samples), 2) if temp_samples else 0.0,
            "sample_count": len(history),
            "pv_produced_kwh": energy["pv_produced"],
            "load_consumed_kwh": energy["load_consumed"],
            "grid_imported_kwh": energy["grid_imported"],
            "battery_charge_kwh": energy["battery_charge"],
            "battery_discharge_kwh": energy["battery_discharge"],
        }

    def _backfill_daily_aggregate_keys(self, required_keys: set[str]) -> None:
        local_timezone = self._local_timezone()
        for row in self.db.get_daily_aggregates():
            stats = row.get("stats", {})
            if all(key in stats for key in required_keys):
                continue
            bucket_date = date.fromisoformat(row["bucket_date"])
            day_start_local = datetime.combine(bucket_date, datetime.min.time(), tzinfo=local_timezone)
            day_end_local = day_start_local + timedelta(days=1)
            history = self.db.get_samples_between(day_start_local.astimezone(UTC), day_end_local.astimezone(UTC))
            rebuilt = self._build_daily_stats(history)
            if not rebuilt:
                continue
            self.db.upsert_daily_aggregate(row["bucket_date"], {**stats, **rebuilt})

    def _local_day_bounds(self) -> tuple[str, datetime, datetime, str]:
        local_timezone = self._local_timezone()
        now_local = datetime.now(tz=local_timezone)
        day_start_local = datetime.combine(now_local.date(), datetime.min.time(), tzinfo=local_timezone)
        return (
            now_local.date().isoformat(),
            day_start_local.astimezone(UTC),
            day_start_local,
            getattr(local_timezone, "key", None) or str(local_timezone),
        )

    def _local_timezone(self) -> tzinfo:
        timezone_name = DEFAULT_LOCAL_TIMEZONE
        raw_config = self.db.get_setting("automation_night_tariff")
        if raw_config:
            try:
                timezone_name = str(json.loads(raw_config).get("timezone") or DEFAULT_LOCAL_TIMEZONE)
            except (TypeError, json.JSONDecodeError):
                _LOGGER.warning("Invalid night tariff automation timezone config; using %s", DEFAULT_LOCAL_TIMEZONE)
        try:
            return ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError:
            _LOGGER.warning("Unknown timezone %s; using %s", timezone_name, DEFAULT_LOCAL_TIMEZONE)
            try:
                return ZoneInfo(DEFAULT_LOCAL_TIMEZONE)
            except ZoneInfoNotFoundError:
                _LOGGER.warning("Default timezone %s unavailable; using UTC", DEFAULT_LOCAL_TIMEZONE)
                return UTC

    async def execute_command(self, command: CommandRequest) -> str:
        try:
            response = await asyncio.to_thread(self.client.execute_command, command)
        except Exception as exc:
            self.db.record_audit_event(
                command.actor,
                command.command,
                "failure",
                {"payload": command.payload, "error": str(exc)},
            )
            raise

        normalized = str(response).strip().upper()
        if normalized == "NAK":
            error = f'Command "{command.command}" was rejected by the inverter (NAK)'
            self.db.record_audit_event(
                command.actor,
                command.command,
                "failure",
                {"payload": command.payload, "response": response, "error": error},
            )
            raise RuntimeError(error)

        self.db.record_audit_event(command.actor, command.command, "success", {"payload": command.payload, "response": response})
        return response

    def _integrate_energy(self, history: list[dict[str, Any]]) -> dict[str, float]:
        totals = {
            "pv_produced": 0.0,
            "load_consumed": 0.0,
            "grid_imported": 0.0,
            "battery_charge": 0.0,
            "battery_discharge": 0.0,
        }
        if len(history) < 2:
            return totals
        for previous, current in zip(history, history[1:]):
            started = datetime.fromisoformat(previous["collected_at"])
            ended = datetime.fromisoformat(current["collected_at"])
            hours_delta = max((ended - started).total_seconds(), 0.0) / 3600.0
            if hours_delta <= 0:
                continue
            prev_metrics = previous["metrics"]
            curr_metrics = current["metrics"]

            def integrate(key: str) -> float:
                return ((float(prev_metrics.get(key, 0) or 0) + float(curr_metrics.get(key, 0) or 0)) / 2.0) * hours_delta / 1000.0

            totals["pv_produced"] += integrate("pv_total_power")
            totals["load_consumed"] += integrate("ac_output_active_power")
            totals["grid_imported"] += integrate("grid_power")
            totals["battery_charge"] += integrate("battery_charge_power")
            totals["battery_discharge"] += integrate("battery_discharge_power")
        return {key: round(value, 3) for key, value in totals.items()}

    def _group_daily_aggregates(self, daily_rows: list[dict[str, Any]], period: str) -> list[dict[str, Any]]:
        if period == "daily":
            return [{"bucket": row["bucket_date"], "stats": row["stats"]} for row in daily_rows]

        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in daily_rows:
            bucket_date = date.fromisoformat(row["bucket_date"])
            if period == "weekly":
                iso_year, iso_week, _ = bucket_date.isocalendar()
                label = f"{iso_year}-W{iso_week:02d}"
            elif period == "monthly":
                label = bucket_date.strftime("%Y-%m")
            elif period == "yearly":
                label = bucket_date.strftime("%Y")
            else:
                label = row["bucket_date"]
            grouped[label].append(row)

        results = []
        for label, rows in grouped.items():
            results.append({
                "bucket": label,
                "stats": self._aggregate_bucket_stats(rows),
            })
        return sorted(results, key=lambda item: item["bucket"])

    def _aggregate_bucket_stats(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        if not rows:
            return {}
        numeric_keys = set().union(*(row["stats"].keys() for row in rows))
        aggregated: dict[str, Any] = {}
        for key in numeric_keys:
            values = [float(row["stats"].get(key, 0) or 0) for row in rows]
            if key.endswith("_kwh") or key == "sample_count":
                aggregated[key] = round(sum(values), 3 if key.endswith("_kwh") else 0)
            else:
                aggregated[key] = round(statistics.fmean(values), 2) if values else 0.0
        return aggregated

    def _series_summary(self, buckets: list[dict[str, Any]], key: str) -> dict[str, float] | None:
        values = [float(bucket["stats"].get(key, 0) or 0) for bucket in buckets if bucket.get("stats")]
        if not values:
            return None
        return {
            "min": round(min(values), 2),
            "avg": round(statistics.fmean(values), 2),
            "max": round(max(values), 2),
        }
