from __future__ import annotations

import asyncio
import logging
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from axpert_platform.core.client import AxpertClient
from axpert_platform.core.models import CommandRequest, InverterSnapshot

from .db import Database
from .mqtt import MqttPublisher

_LOGGER = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


class PollingService:
    def __init__(self, client: AxpertClient, db: Database, mqtt: MqttPublisher, scan_interval: int):
        self.client = client
        self.db = db
        self.mqtt = mqtt
        self.scan_interval = scan_interval
        self.latest_snapshot: dict[str, Any] | None = None
        self.last_error: str | None = None
        self._task: asyncio.Task | None = None
        self._subscribers: set[asyncio.Queue] = set()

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
                self._update_daily_aggregate()
                self.mqtt.publish_home_assistant_discovery(payload["metrics"])
                self.mqtt.publish_snapshot(payload)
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
                await self._broadcast(stale_payload)
            await asyncio.sleep(self.scan_interval)

    def _build_stale_payload(self, error: str) -> dict[str, Any]:
        previous = self.latest_snapshot or InverterSnapshot(stale=True).to_dict()
        previous["collected_at"] = utc_now().isoformat()
        previous["stale"] = True
        previous.setdefault("alerts", {})
        previous["alerts"]["error"] = error
        return previous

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

    def get_statistics(self) -> dict[str, Any]:
        history = self.get_history(hours=24)
        if not history:
            return {"window_hours": 24, "metrics": {}, "daily": self.db.get_daily_aggregates()}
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
        return {"window_hours": 24, "metrics": metric_stats, "daily": self.db.get_daily_aggregates()}

    def get_totals(self, hours: int = 24) -> dict[str, Any]:
        history = self.get_history(hours=hours)
        if len(history) < 2:
            return {
                "window_hours": hours,
                "energy_kwh": {
                    "pv_produced": 0.0,
                    "load_consumed": 0.0,
                    "grid_imported": 0.0,
                    "battery_charge": 0.0,
                    "battery_discharge": 0.0,
                },
            }

        totals = {
            "pv_produced": 0.0,
            "load_consumed": 0.0,
            "grid_imported": 0.0,
            "battery_charge": 0.0,
            "battery_discharge": 0.0,
        }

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

            totals["pv_produced"] += integrate("pv_power")
            totals["load_consumed"] += integrate("ac_output_active_power")
            totals["grid_imported"] += integrate("grid_power")
            totals["battery_charge"] += integrate("battery_charge_power")
            totals["battery_discharge"] += integrate("battery_discharge_power")

        return {
            "window_hours": hours,
            "energy_kwh": {key: round(value, 3) for key, value in totals.items()},
        }

    def get_dashboard_summary(self) -> dict[str, Any]:
        stats = self.get_statistics()
        totals = self.get_totals(hours=24)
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
        }

    def _update_daily_aggregate(self) -> None:
        history = self.get_history(hours=24)
        if not history:
            return
        bucket = utc_now().date().isoformat()
        pv_samples = [float(item["metrics"].get("pv_power", 0) or 0) for item in history]
        load_samples = [float(item["metrics"].get("ac_output_active_power", 0) or 0) for item in history]
        grid_samples = [float(item["metrics"].get("grid_power", 0) or 0) for item in history]
        stats = {
            "pv_power_avg": round(statistics.fmean(pv_samples), 2) if pv_samples else 0.0,
            "load_power_avg": round(statistics.fmean(load_samples), 2) if load_samples else 0.0,
            "grid_power_avg": round(statistics.fmean(grid_samples), 2) if grid_samples else 0.0,
            "sample_count": len(history),
        }
        self.db.upsert_daily_aggregate(bucket, stats)

    async def execute_command(self, command: CommandRequest) -> str:
        response = await asyncio.to_thread(self.client.execute_command, command)
        self.db.record_audit_event(command.actor, command.command, "success", {"payload": command.payload, "response": response})
        return response
