from __future__ import annotations

import asyncio
import json
import logging
import statistics
import threading
from time import monotonic
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from axpert_platform.core.client import AxpertClient
from axpert_platform.core.models import CommandRequest, InverterSnapshot

from .battery_statistics import BATTERY_FIELDS, aggregate_battery_stats, analyze_battery_history
from .db import Database
from .historical_savings import project_historical
from .metrics import AppMetrics
from .mqtt import MqttPublisher
from .savings import accounting_record, project_accounting, accounting_coverage, valid_accounting, NET_SAVINGS_EFFECTIVE_DATE
from .tariffs import (
    DEFAULT_TARIFF_TIMEZONE,
    aggregate_tariff_breakdowns,
    calculate_grid_import_cost,
    load_grid_import_tariff_config,
    load_grid_import_tariff_revisions,
    tariff_breakdown_for_daily_stats,
)
from .thermal import (
    THERMAL_CRITICAL_C,
    THERMAL_RECOVERY_C,
    THERMAL_WARNING_C,
    metric_float,
    thermal_context,
    thermal_level,
)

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
        self.last_storage_error: str | None = None
        self._last_lifetime_totals: dict[str, Any] = {}
        self._task: asyncio.Task | None = None
        self._subscribers: set[asyncio.Queue] = set()
        self._mqtt_disconnect_since: datetime | None = None
        self._prev_mode: str | None = None
        self._prev_warning_bits: set[int] = set()
        self._warning_state_initialized = False
        self._low_battery_active: bool = False
        self._thermal_level = "normal"
        self._thermal_peak_temperature: float | None = None
        self._aggregate_lock = threading.Lock()
        self._last_daily_aggregate_at: datetime | None = None
        self._battery_history_cache: dict[tuple[str, str, str], dict[str, Any]] = {}

    async def start(self) -> None:
        if self._task is None or self._task.done():
            if self._task is not None and not self._task.cancelled():
                self._task.exception()
            self._task = asyncio.create_task(self._run(), name="axpert-poller")

    def set_scan_interval(self, seconds: int) -> None:
        self.scan_interval = max(1, int(seconds))

    def set_client(self, client: Any) -> None:
        self.client = client
        self.latest_snapshot = None
        self.last_error = None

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
            cycle_started = monotonic()
            try:
                snapshot = await asyncio.to_thread(self.client.read_snapshot)
                payload = snapshot.to_dict()
                self.last_error = None
            except Exception as exc:
                self.last_error = str(exc)
                _LOGGER.exception("Reading inverter failed: %s", exc)
                payload = self._build_stale_payload(str(exc))

            self.latest_snapshot = payload
            # Broadcast hardware readings before potentially slow storage work.
            await self._broadcast(payload)
            try:
                await asyncio.to_thread(self.db.store_sample,
                    collected_at=payload["collected_at"],
                    metrics=payload["metrics"],
                    alerts=payload["alerts"],
                    stale=payload["stale"],
                )
                if not payload["stale"]:
                    await asyncio.to_thread(self._evaluate_alert_events, payload)
                now = utc_now()
                if (
                    not payload["stale"] and (self._last_daily_aggregate_at is None
                    or now - self._last_daily_aggregate_at >= timedelta(seconds=60)
                    )
                ):
                    await asyncio.to_thread(self._update_daily_aggregate)
                    self._last_daily_aggregate_at = utc_now()
                self._last_lifetime_totals = await asyncio.to_thread(self.get_lifetime_totals)
                self.last_storage_error = None
            except Exception as exc:
                self.last_storage_error = str(exc)
                _LOGGER.exception("History storage failed; inverter polling will retry: %s", exc)
                payload.setdefault("alerts", {})["storage_error"] = str(exc)
                # Do not write another sample from this error handler: a second
                # locked write used to escape and permanently kill the poller.

            try:
                lifetime_totals = self._last_lifetime_totals
                system_status = {
                    "scan_interval": self.scan_interval,
                    "last_error": self.last_error,
                    "last_storage_error": self.last_storage_error,
                }
                self.mqtt.publish_home_assistant_discovery()
                self.mqtt.publish_snapshot(payload, lifetime_totals, system_status)
                if payload["stale"]:
                    self.metrics.record_poll_failure()
                else:
                    self.metrics.record_poll_success()
                self.metrics.update(
                    payload,
                    lifetime_totals,
                    scan_interval=self.scan_interval,
                    mqtt_connected=self.mqtt.public_config().get("mqtt_connected", False),
                    last_error=self.last_error,
                )
            except Exception as exc:
                _LOGGER.exception("Telemetry publishing failed; polling will continue: %s", exc)
            try:
                self._mqtt_watchdog()
            except Exception:
                _LOGGER.exception("MQTT watchdog failed; polling will continue")
            # The interval is a start-to-start target, not an extra delay after USB work.
            elapsed = monotonic() - cycle_started
            await asyncio.sleep(max(0, self.scan_interval - elapsed))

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

    def _warning_detail(self, bit: int, metrics: dict[str, Any], active_bits: set[int]) -> str:
        context = thermal_context(metrics)
        if bit == 9:
            fan_note = " The inverter also reports that the cooling fan is locked." if 10 in active_bits else ""
            return (
                f"The inverter reported an over-temperature condition ({context}). "
                "Reduce load immediately, verify that air inlets and outlets are clear, and confirm the cooling fan is running."
                f"{fan_note} If temperature continues rising, shut the inverter down safely and inspect it."
            )
        if bit == 10:
            return (
                f"The inverter reports a locked cooling fan ({context}). Check for blocked vents, dust, wiring, "
                "or fan failure before operating under high load."
            )
        if bit == 16:
            return f"The inverter reports an output overload ({context}). Reduce connected load immediately."
        return self.QPIWS_DETAILS.get(bit, f"Inverter warning active: {self.QPIWS_LABELS[bit]}")

    def _evaluate_thermal_events(self, metrics: dict[str, Any]) -> None:
        temperature = metric_float(metrics, "heat_sink_temperature")
        if temperature is None:
            return

        self._thermal_peak_temperature = max(self._thermal_peak_temperature or temperature, temperature)
        next_level = thermal_level(temperature, self._thermal_level)
        open_event = self.db.get_open_alert_by_kind("inverter_temperature")

        if next_level == self._thermal_level and not (next_level == "normal" and open_event):
            return

        if next_level == "normal":
            if open_event:
                self.db.resolve_alert_event("inverter_temperature")
            peak = self._thermal_peak_temperature or temperature
            self.db.insert_alert_event(
                kind="inverter_temperature_recovered",
                title="Inverter temperature recovered",
                detail=(
                    f"The heat sink cooled to {temperature:.1f} C after peaking at {peak:.1f} C. "
                    f"The monitoring alert clears at {THERMAL_RECOVERY_C:.0f} C or below."
                ),
                severity="info",
            )
            self._thermal_peak_temperature = temperature
        else:
            severity = "error" if next_level == "critical" else "warn"
            if open_event and open_event.get("severity") == severity:
                self._thermal_level = next_level
                return
            if open_event:
                self.db.resolve_alert_event("inverter_temperature")
            if next_level == "critical":
                title = "Critical inverter temperature"
                detail = (
                    f"Heat sink temperature crossed the {THERMAL_CRITICAL_C:.0f} C critical monitoring threshold "
                    f"({thermal_context(metrics)}). Reduce load immediately and verify cooling fan operation and airflow. "
                    "If it keeps rising, perform a safe shutdown."
                )
            else:
                title = "Inverter temperature warning"
                detail = (
                    f"Heat sink temperature crossed the {THERMAL_WARNING_C:.0f} C early-warning threshold "
                    f"({thermal_context(metrics)}). Check ventilation, dust buildup, fan operation, and recent load growth."
                )
            self.db.insert_alert_event(
                kind="inverter_temperature",
                title=title,
                detail=detail,
                severity=severity,
            )

        self._thermal_level = next_level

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

            if self._warning_state_initialized:
                new_warnings = active_bits - self._prev_warning_bits
                cleared_warnings = self._prev_warning_bits - active_bits
            else:
                new_warnings = set()
                cleared_warnings = set()
                for bit, label in enumerate(self.QPIWS_LABELS):
                    if label.startswith("Reserved"):
                        continue
                    kind = f"qpiws_bit_{bit}"
                    open_event = self.db.get_open_alert_by_kind(kind)
                    if bit in active_bits and not open_event:
                        new_warnings.add(bit)
                    elif bit not in active_bits and open_event:
                        self.db.resolve_alert_event(kind)
                self._warning_state_initialized = True

            for bit in new_warnings:
                label = self.QPIWS_LABELS[bit]
                detail = self._warning_detail(bit, metrics, active_bits)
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
            self._evaluate_thermal_events(metrics)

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
        include_battery_history: bool = True,
    ) -> dict[str, Any]:
        points = max(1, min(int(points), 366))
        self._backfill_daily_aggregate_keys({
            "pv_total_power_avg",
            "pv2_power_avg",
            "grid_import_cost",
            "grid_import_priced_kwh",
            "grid_import_unpriced_kwh",
            "grid_import_tariff_breakdown",
            "locally_supplied_kwh",
            "locally_supplied_priced_kwh",
            "locally_supplied_unpriced_kwh",
            "estimated_savings",
            "estimated_cost_without_local_supply",
        })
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
        selected_dates = {day for bucket in selected for day in bucket["dates"]}
        selected_days = [row for row in daily_rows if row["bucket_date"] in selected_dates]
        self._apply_savings_accounting(selected_days)
        if include_battery_history:
            self._enrich_battery_history(selected_days)
        else:
            # Keep already-saved extrema available to CSV/period aggregation,
            # without reconstructing missing detail from raw samples.
            for row in selected_days:
                saved = row["stats"].get("battery_history")
                if isinstance(saved, dict):
                    row["stats"] = {**row["stats"], **saved}
        selected = self._group_daily_aggregates(selected_days, period=period)

        totals = {
            "pv_produced": round(sum(float(item["stats"].get("pv_produced_kwh", 0) or 0) for item in selected), 3),
            "load_consumed": round(sum(float(item["stats"].get("load_consumed_kwh", 0) or 0) for item in selected), 3),
            "grid_imported": round(sum(float(item["stats"].get("grid_imported_kwh", 0) or 0) for item in selected), 3),
            "battery_charge": round(sum(float(item["stats"].get("battery_charge_kwh", 0) or 0) for item in selected), 3),
            "battery_discharge": round(sum(float(item["stats"].get("battery_discharge_kwh", 0) or 0) for item in selected), 3),
        }
        cost_summary = self._cost_summary_from_buckets(selected)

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
            "costs": cost_summary,
            "tariff_config": self._grid_import_tariff_config(),
            "timezone": str(self._local_timezone()),
            "battery_history_included": include_battery_history,
            "battery": {
                **aggregate_battery_stats(bucket["stats"] for bucket in selected),
                "charged_kwh": totals["battery_charge"],
                "discharged_kwh": totals["battery_discharge"],
                "days_with_detail": sum(bool(row["stats"].get("battery_history_samples")) for row in selected_days),
                "days_in_period": len(selected_days),
            } if include_battery_history else None,
        }

    def _apply_savings_accounting(self, rows: list[dict[str, Any]]) -> None:
        adjustments = self.db.get_historical_savings(min(row['bucket_date'] for row in rows), max(row['bucket_date'] for row in rows)) if rows else {}
        for row in rows:
            adjustment = adjustments.get(row['bucket_date'])
            if adjustment:
                try:
                    row['stats'] = project_historical(row['stats'], adjustment)
                    continue
                except (ValueError, KeyError, TypeError):
                    _LOGGER.exception('Historical savings adjustment no longer matches %s', row['bucket_date'])
                    row['stats'] = {**row['stats'], 'savings_adjustment_conflicts': 1}
            record = row["stats"].get("cost_accounting")
            if row["bucket_date"] < NET_SAVINGS_EFFECTIVE_DATE or not valid_accounting(record):
                record = None
            row["stats"] = project_accounting(row["stats"], record)

    def _enrich_battery_history(self, rows: list[dict[str, Any]]) -> None:
        local_timezone = self._local_timezone()
        today = datetime.now(local_timezone).date().isoformat()
        for row in rows:
            saved = row["stats"].get("battery_history")
            if isinstance(saved, dict) and BATTERY_FIELDS.issubset(saved):
                row["stats"] = {**row["stats"], **saved}
                continue
            if BATTERY_FIELDS.issubset(row["stats"]):
                continue
            key = (row["bucket_date"], str(row.get("updated_at", "")), str(local_timezone))
            with self._aggregate_lock:
                detail = self._battery_history_cache.get(key)
            if detail is None:
                start = datetime.combine(date.fromisoformat(row["bucket_date"]), datetime.min.time(), tzinfo=local_timezone)
                detail = analyze_battery_history(self.db.iter_samples_between(start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)))
                if row["bucket_date"] != today:
                    with self._aggregate_lock:
                        if len(self._battery_history_cache) >= 512:
                            self._battery_history_cache.pop(next(iter(self._battery_history_cache)))
                        self._battery_history_cache[key] = detail
            # Enrich only this response: never rebuild old energy or pricing totals.
            row["stats"] = {**row["stats"], **detail}

    def get_battery_day(self, day: str, threshold_w: float = 2000, resolution_seconds: int = 10) -> dict[str, Any]:
        local_timezone = self._local_timezone()
        start = datetime.combine(date.fromisoformat(day), datetime.min.time(), tzinfo=local_timezone)
        start_utc = start.astimezone(UTC)
        end_utc = (start + timedelta(days=1)).astimezone(UTC)
        result = analyze_battery_history(self.db.iter_samples_between(start_utc, end_utc), detail=True, threshold_w=threshold_w, resolution_seconds=resolution_seconds)
        if not result["summary"]["battery_history_samples"]:
            return {"day": day, "timezone": str(local_timezone), "soc_source": "inverter", **result}
        if resolution_seconds == 0 and len(result["series"]) > 20000:
            resolution_seconds = 10
            result = analyze_battery_history(self.db.iter_samples_between(start_utc, end_utc), detail=True, threshold_w=threshold_w, resolution_seconds=resolution_seconds)
            result["resolution_note"] = "Grouped at 10 seconds to keep the chart below 20,000 points. Interval peaks are preserved."
        if resolution_seconds == 0:
            return {"day": day, "timezone": str(local_timezone), "soc_source": "inverter", **result}
        points = {point["collected_at"]: point for point in result["series"]}
        result["series"] = []
        minute = start_utc
        while minute < end_utc:
            stamp = minute.isoformat()
            result["series"].append(points.get(stamp, {"collected_at": stamp, "soc": None, "charge_peak_w": None, "discharge_peak_w": None}))
            minute += timedelta(seconds=resolution_seconds)
        return {"day": day, "timezone": str(local_timezone), "soc_source": "inverter", **result}

    def get_totals(self, hours: int = 24) -> dict[str, Any]:
        history = self.get_history(hours=hours)
        return {
            "window_hours": hours,
            "energy_kwh": self._integrate_energy(history),
            "grid_import_cost": self._grid_import_cost(history),
        }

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
            "grid_import_cost": self._grid_import_cost(history),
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
        self.rebuild_current_daily_aggregate()

    def rebuild_current_daily_aggregate(self) -> int:
        with self._aggregate_lock:
            bucket, day_start_utc, _, _ = self._local_day_bounds()
            history = self.db.get_recent_samples(day_start_utc)
            stats = self._build_daily_stats(history)
            if not stats:
                return 0
            self.db.upsert_daily_aggregate(bucket, stats)
            return 1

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
        grid_import_cost = self._grid_import_cost(history)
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
            "grid_import_cost": grid_import_cost["total_cost"],
            "grid_import_priced_kwh": grid_import_cost["priced_grid_import_kwh"],
            "grid_import_unpriced_kwh": grid_import_cost["unpriced_grid_import_kwh"],
            "grid_import_tariff_breakdown": tariff_breakdown_for_daily_stats(grid_import_cost),
            "locally_supplied_kwh": grid_import_cost["total_locally_supplied_kwh"],
            "locally_supplied_priced_kwh": grid_import_cost["priced_locally_supplied_kwh"],
            "locally_supplied_unpriced_kwh": grid_import_cost["unpriced_locally_supplied_kwh"],
            # Keep legacy fields gross for safe rollback; responses project the
            # versioned net accounting without rewriting archived records.
            "estimated_savings": grid_import_cost["gross_avoided_grid_cost"],
            "estimated_cost_without_local_supply": round(grid_import_cost["total_cost"] + grid_import_cost["gross_avoided_grid_cost"], 4),
            **({"cost_accounting": accounting_record(grid_import_cost)}
               if datetime.fromisoformat(history[0]["collected_at"]).astimezone(self._local_timezone()).date().isoformat() >= NET_SAVINGS_EFFECTIVE_DATE else {}),
            "battery_charge_kwh": energy["battery_charge"],
            "battery_discharge_kwh": energy["battery_discharge"],
            "battery_history": analyze_battery_history(history),
        }

    def rebuild_daily_aggregates(self) -> int:
        with self._aggregate_lock:
            rebuilt_count = 0
            local_timezone = self._local_timezone()
            for row in self.db.get_daily_aggregates():
                bucket_date = date.fromisoformat(row["bucket_date"])
                day_start_local = datetime.combine(bucket_date, datetime.min.time(), tzinfo=local_timezone)
                day_end_local = day_start_local + timedelta(days=1)
                history = self.db.get_samples_between(day_start_local.astimezone(UTC), day_end_local.astimezone(UTC))
                rebuilt = self._build_daily_stats(history)
                if not rebuilt:
                    continue
                self.db.upsert_daily_aggregate(row["bucket_date"], rebuilt)
                rebuilt_count += 1
            return rebuilt_count

    def _backfill_daily_aggregate_keys(self, required_keys: set[str]) -> None:
        with self._aggregate_lock:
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

        priority_field = ("output_source_priority" if command.command in {"POP00", "POP01", "POP02"}
                          else "charger_source_priority" if command.command in {"PCP00", "PCP01", "PCP02", "PCP03"}
                          else None)
        if priority_field:
            try:
                if normalized != "ACK":
                    raise RuntimeError(f"Unexpected inverter response to {command.command}: {response!r}")
                expected = int(command.command[-2:])
                last_value = None
                for attempt in range(4):
                    rated = await self.read_rated_information()
                    last_value = rated.get(priority_field)
                    if last_value is not None and int(str(last_value)) == expected:
                        break
                    if attempt < 3:
                        await asyncio.sleep(0.75)
                else:
                    raise RuntimeError(f"{command.command} acknowledged but {priority_field} read back {last_value!r}, expected {expected}")
            except Exception as exc:
                self.db.record_audit_event(command.actor, command.command, "failure",
                                           {"payload": command.payload, "response": response, "error": str(exc)})
                raise

        audit_details: dict[str, Any] = {"payload": command.payload, "response": response}
        if priority_field:
            audit_details["verified_" + priority_field] = expected
        if command.command.startswith("MUCHGC") and normalized == "ACK":
            try:
                expected_current = int(command.command[-3:])
                verified_current = await self.verify_utility_charging_current(expected_current)
            except Exception as exc:
                error = str(exc)
                self.db.record_audit_event(
                    command.actor,
                    command.command,
                    "failure",
                    {**audit_details, "error": error},
                )
                raise RuntimeError(error) from exc
            audit_details["verified_max_ac_charging_current"] = verified_current

        self.db.record_audit_event(command.actor, command.command, "success", audit_details)
        return response

    async def read_rated_information(self) -> dict[str, Any]:
        """Read current inverter configuration directly with a fresh QPIRI query."""
        read_rated_information = getattr(self.client, "read_rated_information", None)
        if not callable(read_rated_information):
            raise RuntimeError("The active inverter driver cannot read rated settings")
        rated = await asyncio.to_thread(read_rated_information)
        if not isinstance(rated, dict) or not rated:
            raise RuntimeError("The inverter returned no rated settings")
        return rated

    async def verify_utility_charging_current(
        self,
        expected_current: int,
        attempts: int = 4,
        delay_seconds: float = 0.75,
    ) -> int:
        last_value: Any = None
        last_error: Exception | None = None
        for attempt in range(max(1, attempts)):
            try:
                rated = await self.read_rated_information()
                last_value = rated.get("max_ac_charging_current") if isinstance(rated, dict) else None
                if last_value is not None and int(float(last_value)) == int(expected_current):
                    return int(float(last_value))
            except Exception as exc:
                last_error = exc
            if attempt + 1 < attempts:
                await asyncio.sleep(delay_seconds)

        if last_error is not None and last_value is None:
            raise RuntimeError(f"Inverter acknowledged the command, but QPIRI read-back failed: {last_error}")
        raise RuntimeError(
            "Inverter acknowledged the command, but QPIRI read back "
            f"{last_value!r}A instead of {int(expected_current)}A"
        )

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
            return [{"bucket": row["bucket_date"], "stats": row["stats"], "dates": [row["bucket_date"]]} for row in daily_rows]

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
                "dates": [row["bucket_date"] for row in rows],
            })
        return sorted(results, key=lambda item: item["bucket"])

    def _aggregate_bucket_stats(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        if not rows:
            return {}
        numeric_keys = set().union(*(row["stats"].keys() for row in rows))
        aggregated: dict[str, Any] = {}
        for key in numeric_keys:
            if key in BATTERY_FIELDS:
                continue
            if key == "grid_import_tariff_breakdown":
                aggregated[key] = aggregate_tariff_breakdowns(rows)
                continue
            if any(isinstance((row.get("stats") or {}).get(key), dict) for row in rows):
                continue
            values = [float(row["stats"].get(key, 0) or 0) for row in rows]
            if key.endswith("_kwh") or key == "sample_count" or key in {
                "grid_import_cost",
                "estimated_savings",
                "estimated_cost_without_local_supply",
                "gross_avoided_grid_cost", "grid_excess_cost", "unpriced_load_kwh", "legacy_gross_savings", "net_savings_new_method_days",
                "original_gross_estimate", "original_grid_import_cost", "savings_adjusted_days",
                "savings_observed_seconds", "savings_calendar_seconds", "savings_adjustment_conflicts",
            }:
                aggregated[key] = round(
                    sum(values),
                    4 if key in {"grid_import_cost", "estimated_savings", "estimated_cost_without_local_supply", "gross_avoided_grid_cost", "grid_excess_cost", "legacy_gross_savings", "net_savings_new_method_days", "original_gross_estimate", "original_grid_import_cost", "savings_observed_seconds", "savings_calendar_seconds"}
                    else 3 if key.endswith("_kwh") else 0,
                )
            else:
                aggregated[key] = round(statistics.fmean(values), 2) if values else 0.0
        coverage = accounting_coverage(rows)
        if any("savings_days_known" in row["stats"] for row in rows) and (coverage["savings_days_known"] != len(rows) or coverage["savings_days_unpriced"]):
            for field in ("estimated_savings", "estimated_cost_without_local_supply", "grid_excess_cost"):
                aggregated[field] = None
        if coverage["savings_days_unpriced"]:
            aggregated["net_savings_new_method_days"] = None
        return {**aggregated, **aggregate_battery_stats(row["stats"] for row in rows), **coverage}

    def _series_summary(self, buckets: list[dict[str, Any]], key: str) -> dict[str, float] | None:
        values = [float(bucket["stats"].get(key, 0) or 0) for bucket in buckets if bucket.get("stats")]
        if not values:
            return None
        return {
            "min": round(min(values), 2),
            "avg": round(statistics.fmean(values), 2),
            "max": round(max(values), 2),
        }

    def _grid_import_tariff_config(self) -> dict[str, Any]:
        return load_grid_import_tariff_config(self.db, fallback_timezone=DEFAULT_TARIFF_TIMEZONE)

    def _grid_import_cost(self, history: list[dict[str, Any]]) -> dict[str, Any]:
        config = self._grid_import_tariff_config()
        revisions = load_grid_import_tariff_revisions(self.db, fallback_timezone=DEFAULT_TARIFF_TIMEZONE)
        return calculate_grid_import_cost(
            history,
            config,
            self._grid_import_tariff_timezone(config),
            revisions=revisions,
        )

    def _cost_summary_from_buckets(self, buckets: list[dict[str, Any]]) -> dict[str, Any]:
        config = self._grid_import_tariff_config()
        breakdown = aggregate_tariff_breakdowns(buckets)
        tariffs = []
        for period in config.get("periods", []):
            item = breakdown.get(str(period.get("id")), {})
            tariffs.append({
                "id": period.get("id"),
                "label": period.get("label"),
                "start": item.get("start", period.get("start")),
                "end": item.get("end", period.get("end")),
                "schedule_ranges": item.get('schedule_ranges', []),
                "price_per_kwh": period.get("price_per_kwh", 0),
                "color": period.get("color"),
                "kwh": round(float(item.get("kwh", 0) or 0), 3),
                "cost": round(float(item.get("cost", 0) or 0), 4),
                "saved_kwh": round(float(item.get("saved_kwh", 0) or 0), 3),
                "savings": round(float(item.get("savings", 0) or 0), 4),
                "min_price_per_kwh": item.get("min_price_per_kwh", period.get("price_per_kwh", 0)),
                "max_price_per_kwh": item.get("max_price_per_kwh", period.get("price_per_kwh", 0)),
            })
        known_tariffs = {str(item.get("id")) for item in tariffs}
        for tariff_id, item in breakdown.items():
            if str(tariff_id) in known_tariffs:
                continue
            tariffs.append({**item})
        total_grid_import = round(sum(float((bucket.get("stats") or {}).get("grid_imported_kwh", 0) or 0) for bucket in buckets), 3)
        priced_kwh = round(sum(float((bucket.get("stats") or {}).get("grid_import_priced_kwh", 0) or 0) for bucket in buckets), 3)
        unpriced_kwh = round(sum(float((bucket.get("stats") or {}).get("grid_import_unpriced_kwh", 0) or 0) for bucket in buckets), 3)
        total_cost = round(sum(float((bucket.get("stats") or {}).get("grid_import_cost", 0) or 0) for bucket in buckets), 4)
        locally_supplied_kwh = round(sum(float((bucket.get("stats") or {}).get("locally_supplied_kwh", 0) or 0) for bucket in buckets), 3)
        locally_supplied_priced_kwh = round(sum(float((bucket.get("stats") or {}).get("locally_supplied_priced_kwh", 0) or 0) for bucket in buckets), 3)
        locally_supplied_unpriced_kwh = round(sum(float((bucket.get("stats") or {}).get("locally_supplied_unpriced_kwh", 0) or 0) for bucket in buckets), 3)
        estimated_savings = round(sum(float((bucket.get("stats") or {}).get("estimated_savings", 0) or 0) for bucket in buckets), 4)
        estimated_cost_without_local_supply = round(
            sum(float((bucket.get("stats") or {}).get("estimated_cost_without_local_supply", 0) or 0) for bucket in buckets),
            4,
        )
        coverage = accounting_coverage(buckets)
        total_days = sum(len(bucket.get("dates", [])) for bucket in buckets)
        def summed(key):
            return sum(float((b.get('stats') or {}).get(key, 0) or 0) for b in buckets)
        adjusted_days = int(summed('savings_adjusted_days'))
        calendar_seconds = summed('savings_calendar_seconds')
        observed_seconds = summed('savings_observed_seconds')
        historical = {'days': adjusted_days, 'observed_seconds': round(observed_seconds, 3),
            'unobserved_seconds': round(calendar_seconds - observed_seconds, 3),
            'coverage_percent': round(observed_seconds / calendar_seconds * 100, 3) if calendar_seconds else None,
            'original_gross_estimate': round(summed('original_gross_estimate'), 4),
            'original_grid_import_cost': round(summed('original_grid_import_cost'), 4),
            'currency': 'EUR', 'partial_estimate': True} if adjusted_days else None
        currency_mismatch = bool(adjusted_days and adjusted_days < total_days and config.get('currency', 'BGN') != 'EUR')
        complete = coverage["savings_days_known"] == total_days and not coverage["savings_days_unpriced"]
        if not complete or currency_mismatch:
            estimated_savings = estimated_cost_without_local_supply = None
            for item in tariffs:
                item["savings"] = None
        if currency_mismatch:
            total_cost = None
            for item in tariffs:
                item['cost'] = None
        for item in tariffs:
            original = breakdown.get(str(item.get("id")), {})
            for field in ("gross_savings", "baseline_cost", "grid_excess_cost"):
                item[field] = original.get(field, 0) if not currency_mismatch else None
        return {
            "enabled": bool(config.get("enabled", True)),
            "provider": 'electrohold' if adjusted_days and adjusted_days == total_days else config.get("provider", "custom"),
            "currency": 'EUR' if adjusted_days else config.get("currency", "BGN"),
            'currency_mismatch': currency_mismatch,
            'historical_adjustment': historical,
            'historical_adjustment_conflicts': int(summed('savings_adjustment_conflicts')),
            "timezone": config.get("timezone", DEFAULT_TARIFF_TIMEZONE),
            "total_grid_import_kwh": total_grid_import,
            "priced_grid_import_kwh": priced_kwh,
            "unpriced_grid_import_kwh": unpriced_kwh,
            "total_cost": total_cost,
            "total_locally_supplied_kwh": locally_supplied_kwh,
            "priced_locally_supplied_kwh": locally_supplied_priced_kwh,
            "unpriced_locally_supplied_kwh": locally_supplied_unpriced_kwh,
            "estimated_savings": estimated_savings,
            "estimated_cost_without_local_supply": estimated_cost_without_local_supply,
            "gross_avoided_grid_cost": round(sum(float(b["stats"].get("gross_avoided_grid_cost", 0) or 0) for b in buckets), 4) if not currency_mismatch else None,
            "grid_excess_cost": round(sum(float(b["stats"].get("grid_excess_cost", 0) or 0) for b in buckets), 4) if complete and not currency_mismatch else None,
            "unpriced_load_kwh": round(sum(float(b["stats"].get("unpriced_load_kwh", 0) or 0) for b in buckets), 3),
            "accounting_version": 2,
            "accounting_effective_from": NET_SAVINGS_EFFECTIVE_DATE,
            "legacy_gross_savings": round(sum(float(b["stats"].get("legacy_gross_savings", 0) or 0) for b in buckets), 4),
            "net_savings_new_method_days": round(sum(float(b["stats"].get("net_savings_new_method_days", 0) or 0) for b in buckets), 4) if not coverage["savings_days_unpriced"] and not currency_mismatch else None,
            "coverage": {"total_days": total_days, "net_days": coverage["savings_days_known"],
                "legacy_days": coverage["savings_days_legacy"], "unpriced_days": coverage["savings_days_unpriced"]},
            "tariffs": tariffs,
        }

    def _grid_import_tariff_timezone(self, config: dict[str, Any] | None = None) -> tzinfo:
        timezone_name = str((config or self._grid_import_tariff_config()).get("timezone") or DEFAULT_TARIFF_TIMEZONE)
        try:
            return ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError:
            _LOGGER.warning("Unknown grid import tariff timezone %s; using %s", timezone_name, DEFAULT_TARIFF_TIMEZONE)
            try:
                return ZoneInfo(DEFAULT_TARIFF_TIMEZONE)
            except ZoneInfoNotFoundError:
                _LOGGER.warning("Default tariff timezone %s unavailable; using UTC", DEFAULT_TARIFF_TIMEZONE)
                return UTC
