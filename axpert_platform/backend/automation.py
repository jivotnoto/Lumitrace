from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .open_meteo import OpenMeteoForecastService

from axpert_platform.core.commands import build_utility_charging_current_command
from axpert_platform.core.models import CommandRequest

from .weather import WeatherForecastError, WttrForecastService


_LOGGER = logging.getLogger(__name__)


DEFAULT_NIGHT_TARIFF_AUTOMATION = {
    "enabled": False,
    "timezone": "Europe/Sofia",
    "summer_trigger_time": "23:00",
    "winter_trigger_time": "22:00",
    "night_output_source_priority": "0",
    "night_charger_source_priority": "0",
    "night_ac_charging_current": 30,
    "morning_revert_enabled": True,
    "summer_revert_time": "07:00",
    "winter_revert_time": "07:00",
    "morning_output_source_priority": "2",
    "morning_charger_source_priority": "3",
    "weather_aware_enabled": False,
    "weather_location": "Sofia, Bulgaria",
    "weather_cloud_threshold_percent": 70,
    "weather_precipitation_threshold_percent": 60,
    "weather_sunshine_threshold_hours": 3.0,
    "weather_failure_policy": "skip",
    "weather_provider": "wttr",
    "weather_refresh_interval_minutes": 90,
    "weather_pre_night_minutes": 5,
}


OUTPUT_SOURCE_COMMANDS = {
    "0": "POP00",
    "1": "POP01",
    "2": "POP02",
}


CHARGER_SOURCE_COMMANDS = {
    "0": "PCP00",
    "1": "PCP01",
    "2": "PCP02",
    "3": "PCP03",
}


DISABLED_REVERT_COMMANDS = ["POP02", "PCP03"]
OFFICIAL_UTILITY_CHARGING_CURRENT_OPTIONS = [2, 10, *range(20, 151, 10)]
SUPPORTED_NIGHT_AC_CHARGING_CURRENTS = set(OFFICIAL_UTILITY_CHARGING_CURRENT_OPTIONS)
WEATHER_REFRESH_RETRY = timedelta(minutes=30)
WEATHER_TRANSIENT_REFRESH_RETRY = timedelta(minutes=5)


def parse_charging_current_options(raw: str) -> list[int]:
    return [int(value) for value in re.findall(r"\d+", raw or "")]


def official_utility_charging_current_options(values: list[int]) -> list[int]:
    return list(OFFICIAL_UTILITY_CHARGING_CURRENT_OPTIONS)


class NightTariffAutomationService:
    CONFIG_KEY = "automation_night_tariff"
    STATE_KEY = "automation_night_tariff_state"

    def __init__(self, db: Any, poller: Any, weather: Any | None = None):
        self.db = db
        self.poller = poller
        self.weather = weather or WttrForecastService()
        self.open_meteo = OpenMeteoForecastService()
        self._task: asyncio.Task | None = None
        self._command_lock = asyncio.Lock()

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="night-tariff-automation")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    def read_config(self) -> dict[str, Any]:
        return self._normalize_config(self._read_json_setting(self.CONFIG_KEY))

    def update_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        current = self.read_config()
        updated = {
            **current,
            **{
                key: payload[key]
                for key in [
                    "enabled",
                    "timezone",
                    "summer_trigger_time",
                    "winter_trigger_time",
                    "night_output_source_priority",
                    "night_charger_source_priority",
                    "night_ac_charging_current",
                    "morning_revert_enabled",
                    "summer_revert_time",
                    "winter_revert_time",
                    "morning_output_source_priority",
                    "morning_charger_source_priority",
                    "weather_aware_enabled",
                    "weather_location",
                    "weather_cloud_threshold_percent",
                    "weather_precipitation_threshold_percent",
                    "weather_sunshine_threshold_hours",
                    "weather_failure_policy",
                    "weather_provider",
                    "weather_refresh_interval_minutes",
                    "weather_pre_night_minutes",
                ]
                if key in payload
            },
        }
        normalized = self._normalize_config(updated)
        self.db.set_setting(self.CONFIG_KEY, normalized)
        weather_keys = {
            "weather_aware_enabled",
            "weather_location",
            "weather_cloud_threshold_percent",
            "weather_precipitation_threshold_percent",
            "weather_sunshine_threshold_hours",
            "weather_failure_policy",
            "weather_provider",
            "weather_refresh_interval_minutes",
            "weather_pre_night_minutes",
            "timezone",
            "summer_trigger_time",
            "winter_trigger_time",
        }
        if any(current.get(key) != normalized.get(key) for key in weather_keys):
            state = self._read_json_setting(self.STATE_KEY)
            state.pop("weather_refresh_marker", None)
            state.pop("weather_refresh_attempt_marker", None)
            state.pop("last_weather_refresh_attempt_at_utc", None)
            self.db.set_setting(self.STATE_KEY, state)
        if any(current[key] != normalized[key] for key in ("timezone", "summer_revert_time", "winter_revert_time")):
            state = self._read_json_setting(self.STATE_KEY)
            started = self._parse_datetime(state.get("pending_charge_started_at"))
            if state.get("pending_revert_kind") == "morning_revert" and started:
                self._arm_revert(normalized, now=started.astimezone(self._safe_zoneinfo(normalized["timezone"])))
        return normalized

    def get_status(self) -> dict[str, Any]:
        config = self.read_config()
        runtime_state = self._read_json_setting(self.STATE_KEY)
        timezone_name = str(config["timezone"])
        timezone = self._safe_zoneinfo(timezone_name)
        now_local = datetime.now(tz=timezone)
        is_summer = bool(now_local.dst() and now_local.dst() != timedelta(0))
        night_trigger = str(config["summer_trigger_time"] if is_summer else config["winter_trigger_time"])
        morning_trigger = str(config["summer_revert_time"] if is_summer else config["winter_revert_time"])
        
        # Human-readable priority labels
        output_priority_labels = {
            "0": "Utility Solar Battery",
            "1": "Solar Utility Battery",
            "2": "Solar Battery Utility",
        }
        charger_priority_labels = {
            "0": "Utility First",
            "1": "Solar First",
            "2": "Solar + Utility",
            "3": "Solar Only",
        }
        
        night_output_priority = str(config.get("night_output_source_priority", "0"))
        night_charger_priority = str(config.get("night_charger_source_priority", "0"))
        night_ac_charging_current = int(config.get("night_ac_charging_current", 30))
        morning_output_priority = str(config.get("morning_output_source_priority", "1"))
        morning_charger_priority = str(config.get("morning_charger_source_priority", "1"))
        
        current_status_message = (
            f"Night Output: {output_priority_labels.get(night_output_priority, 'Unknown')} ({OUTPUT_SOURCE_COMMANDS.get(night_output_priority, 'Unknown')}), "
            f"Night Charger: {charger_priority_labels.get(night_charger_priority, 'Unknown')} ({CHARGER_SOURCE_COMMANDS.get(night_charger_priority, 'Unknown')}), "
            f"Night AC Current: {night_ac_charging_current}A"
        )
        night_ac_charging_command = build_utility_charging_current_command(
            night_ac_charging_current,
            self._inverter_model_id(),
        )
        
        return {
            "config": config,
            "runtime": {
                "timezone": timezone_name,
                "is_summer_time": is_summer,
                "active_night_trigger_time": night_trigger,
                "active_morning_trigger_time": morning_trigger,
                "next_night_trigger_local": self._next_trigger_iso(now_local, night_trigger),
                "next_morning_trigger_local": self._next_morning(config, now_local).isoformat(),
                "current_status_message": current_status_message,
                "night_ac_charging_command": night_ac_charging_command,
                "utility_charging_command_width": len(night_ac_charging_command.removeprefix("MUCHGC")),
                "night_output_description": f"{output_priority_labels.get(night_output_priority, 'Unknown')} ({OUTPUT_SOURCE_COMMANDS.get(night_output_priority, 'Unknown')})",
                "night_charger_description": f"{charger_priority_labels.get(night_charger_priority, 'Unknown')} ({CHARGER_SOURCE_COMMANDS.get(night_charger_priority, 'Unknown')})",
                "morning_output_description": f"{output_priority_labels.get(morning_output_priority, 'Unknown')} ({OUTPUT_SOURCE_COMMANDS.get(morning_output_priority, 'Unknown')})",
                "morning_charger_description": f"{charger_priority_labels.get(morning_charger_priority, 'Unknown')} ({CHARGER_SOURCE_COMMANDS.get(morning_charger_priority, 'Unknown')})",
                "weather_request_url": self._weather_service(config).request_url(str(config["weather_location"])),
                "weather_refresh_interval_minutes": config["weather_refresh_interval_minutes"],
                "next_weather_refresh_local": self._next_weather_refresh_iso(now_local, config),
                "last_weather_check": runtime_state.get("last_weather_check"),
                "last_runs": runtime_state.get("last_runs", {}),
                "pending_revert_at": runtime_state.get("pending_revert_at"),
                "revert_retry_at": runtime_state.get("revert_retry_at"),
            },
        }

    async def check_weather(
        self,
        payload: dict[str, Any] | None = None,
        *,
        force_refresh: bool = True,
    ) -> dict[str, Any]:
        config = self._normalize_config({**self.read_config(), **(payload or {})})
        timezone = self._safe_zoneinfo(str(config["timezone"]))
        result = await self._weather_gate(config, datetime.now(tz=timezone), force_refresh=force_refresh)
        state = self._read_json_setting(self.STATE_KEY)
        state["last_weather_check"] = result
        self.db.set_setting(self.STATE_KEY, state)
        return result

    async def charge_now(self, actor: str = "admin") -> dict[str, Any]:
        async with self._command_lock:
            return await self._charge_now(actor)

    async def apply_charging_current(self, current: int, actor: str) -> dict[str, Any]:
        if type(current) is not int or current not in SUPPORTED_NIGHT_AC_CHARGING_CURRENTS:
            raise ValueError("Current must be one of 2, 10, 20, 30 ... 150A")
        async with self._command_lock:
            command = build_utility_charging_current_command(current, self._inverter_model_id())
            self.db.record_audit_event(actor, "apply_night_charging_current", "requested", {"current": current, "command": command})
            try:
                # PollingService verifies MUCHGC with fresh QPIRI before returning ACK.
                response = await self.poller.execute_command(CommandRequest(
                    command=command, payload={"source": "night_tariff_manual", "action": "apply_current"}, actor=actor))
                if str(response).strip().upper() != "ACK":
                    raise RuntimeError(f"Unexpected response to {command}: {response!r}")
                self.update_config({"night_ac_charging_current": current})
            except Exception as exc:
                self.db.record_audit_event(actor, "apply_night_charging_current", "failure", {"command": command, "error": str(exc)})
                raise
            self.db.record_audit_event(actor, "apply_night_charging_current", "success", {"current": current, "command": command})
            return {"status": "success", "current": current, "command": command, "automation": self.get_status()}

    async def _charge_now(self, actor: str) -> dict[str, Any]:
        """Immediately apply the configured night charging settings."""
        config = self.read_config()
        self._arm_revert(config)
        commands = self._build_night_start_commands(config)
        results: list[dict[str, str]] = []
        for command in commands:
            try:
                response = await self.poller.execute_command(
                    CommandRequest(command=command, payload={"source": "night_tariff_manual", "action": "charge_now"}, actor=actor)
                )
                results.append({"command": command, "response": response, "status": "success"})
            except Exception as exc:
                results.append({"command": command, "response": "", "status": "failure", "error": str(exc)})
        success = all(r["status"] == "success" for r in results)
        self.db.record_audit_event(actor, "night_tariff_charge_now", "success" if success else "failure", {"commands": results})
        self._record_manual_run("charge_now", results, success)
        return {"action": "charge_now", "status": "success" if success else "partial_failure", "commands": results}

    async def stop_charging(self, actor: str = "admin") -> dict[str, Any]:
        async with self._command_lock:
            return await self._stop_charging(actor)

    async def _stop_charging(self, actor: str) -> dict[str, Any]:
        """Revert to SBU output + Solar Only charger."""
        self._arm_revert(self.read_config(), immediate=True)
        commands = list(DISABLED_REVERT_COMMANDS)  # POP02 + PCP03
        results: list[dict[str, str]] = []
        for command in commands:
            try:
                response = await self.poller.execute_command(
                    CommandRequest(command=command, payload={"source": "night_tariff_manual", "action": "stop_charging"}, actor=actor)
                )
                results.append({"command": command, "response": response, "status": "success"})
            except Exception as exc:
                results.append({"command": command, "response": "", "status": "failure", "error": str(exc)})
        success = all(r["status"] == "success" for r in results)
        if success:
            self._clear_pending_revert()
            self._mark_completed_stop()
        else:
            self._defer_revert_retry()
        self.db.record_audit_event(actor, "night_tariff_stop_charging", "success" if success else "failure", {"commands": results})
        self._record_manual_run("stop_charging", results, success)
        return {"action": "stop_charging", "status": "success" if success else "partial_failure", "commands": results,
                "note": "SBU and solar-only settings requested. Battery/BMS protections and return-to-battery thresholds can still keep the inverter on grid."}

    def _arm_revert(self, config: dict[str, Any], *, immediate: bool = False, now: datetime | None = None) -> None:
        now = now or datetime.now(self._safe_zoneinfo(config["timezone"]))
        due = now if immediate else self._next_morning(config, now)
        state = self._read_json_setting(self.STATE_KEY)
        if immediate:
            state.pop("pending_charge_started_at", None)
        else:
            state["pending_charge_started_at"] = now.isoformat()
        state["pending_revert_at"] = due.isoformat()
        state["pending_revert_kind"] = "manual_stop" if immediate else "morning_revert"
        state.pop("revert_retry_at", None)
        self.db.set_setting(self.STATE_KEY, state)

    def _next_morning(self, config: dict[str, Any], now: datetime) -> datetime:
        for offset in (0, 1):
            day = now + timedelta(days=offset)
            key = "summer_revert_time" if bool(day.dst()) else "winter_revert_time"
            hour, minute = self._parse_time(config[key])
            due = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if due > now:
                return due
        raise RuntimeError("Cannot resolve next morning revert")

    def _record_manual_run(self, action: str, commands: list, success: bool) -> None:
        now = datetime.now(self._safe_zoneinfo(self.read_config()["timezone"]))
        state = self._read_json_setting(self.STATE_KEY)
        state.setdefault("last_runs", {})[action] = {
            "action": action, "last_run_at_local": now.isoformat(),
            "last_run_at_utc": now.astimezone(timezone.utc).isoformat(),
            "last_status": "success" if success else "failure", "commands": commands,
            "last_error": "; ".join(item.get("error", "") for item in commands if item["status"] != "success"),
        }
        self.db.set_setting(self.STATE_KEY, state)

    def _clear_pending_revert(self) -> None:
        state = self._read_json_setting(self.STATE_KEY)
        for key in ("pending_revert_at", "pending_revert_kind", "revert_retry_at", "pending_charge_started_at"):
            state.pop(key, None)
        self.db.set_setting(self.STATE_KEY, state)

    def _defer_revert_retry(self) -> None:
        state = self._read_json_setting(self.STATE_KEY)
        state["revert_retry_at"] = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
        self.db.set_setting(self.STATE_KEY, state)

    def _mark_completed_stop(self) -> None:
        config = self.read_config()
        now = datetime.now(self._safe_zoneinfo(config["timezone"]))
        state = self._read_json_setting(self.STATE_KEY)
        markers = state.setdefault("markers", {})
        # Do not immediately undo a manual stop with the current schedule slot.
        for action in self._resolve_due_actions(config, now, bool(now.dst())):
            markers[action["name"]] = f"{action['name']}|{action.get('date', now.date().isoformat())}|{action['trigger_time']}"
        self.db.set_setting(self.STATE_KEY, state)

    async def apply_disabled_revert(self, reason: str = "automation_disabled") -> bool:
        async with self._command_lock:
            return await self._apply_disabled_revert(reason)

    async def _apply_disabled_revert(self, reason: str) -> bool:
        self._arm_revert(self.read_config(), immediate=True)
        success = await self._send_disabled_revert(reason)
        if success:
            self._clear_pending_revert()
        else:
            self._defer_revert_retry()
        state = self._read_json_setting(self.STATE_KEY)
        state["was_enabled"] = False
        self.db.set_setting(self.STATE_KEY, state)
        return success

    async def _run(self) -> None:
        while True:
            try:
                await self._maybe_run()
            except Exception as exc:
                _LOGGER.warning("Night tariff automation check failed: %s", exc)
            await asyncio.sleep(20)

    async def _maybe_run(self) -> None:
        async with self._command_lock:
            await self._maybe_run_locked()
        config = self.read_config()
        await self._maybe_refresh_weather(config, self._read_json_setting(self.STATE_KEY),
                                          datetime.now(self._safe_zoneinfo(config["timezone"])))

    async def _maybe_run_locked(self, now_local: datetime | None = None) -> None:
        config = self.read_config()
        state = self._read_json_setting(self.STATE_KEY)
        was_enabled = bool(state.get("was_enabled", False))
        is_enabled = bool(config.get("enabled", False))
        
        # When automation is disabled, send revert commands to safe defaults
        if was_enabled and not is_enabled:
            await self._apply_disabled_revert("automation_disabled")
            return
        
        # Store current enabled state for next check
        state["was_enabled"] = is_enabled
        self.db.set_setting(self.STATE_KEY, state)

        timezone = self._safe_zoneinfo(str(config["timezone"]))
        now_local = now_local or datetime.now(tz=timezone)

        is_summer = bool(now_local.dst() and now_local.dst() != timedelta(0))
        _LOGGER.debug(f"Night tariff check: enabled={config.get('enabled')}, is_summer={is_summer}, night_output_prio={config.get('night_output_source_priority')}, night_charger_prio={config.get('night_charger_source_priority')}")
        actions = self._resolve_due_actions(config, now_local, is_summer)
        if not is_enabled:
            actions = [action for action in actions if action["name"] != "night_start"]
        pending = self._parse_datetime(state.get("pending_revert_at"))
        if pending is not None:
            # A daytime manual start lasts until its next morning, not an overdue
            # once-daily catch-up from earlier today. A failed Stop retries immediately.
            actions = [action for action in actions if action["name"] != "morning_revert"]
            if now_local >= pending:
                actions = [{"name": "morning_revert", "trigger_time": pending.astimezone(timezone).strftime("%H:%M"),
                            "date": pending.astimezone(timezone).date().isoformat(), "pending": True,
                            "commands": list(DISABLED_REVERT_COMMANDS) if state.get("pending_revert_kind") == "manual_stop"
                            else self._morning_commands(config)}]
        if not actions:
            return

        state = self._read_json_setting(self.STATE_KEY)
        markers = state.get("markers", {}) if isinstance(state.get("markers"), dict) else {}
        last_runs = state.get("last_runs", {}) if isinstance(state.get("last_runs"), dict) else {}

        for action in actions:
            marker = f"{action['name']}|{action.get('date', now_local.date().isoformat())}|{action['trigger_time']}"
            if not action.get("pending") and str(markers.get(action["name"], "")) == marker:
                continue
            retry = self._parse_datetime(state.get("revert_retry_at"))
            if action["name"] == "morning_revert" and retry and now_local < retry:
                continue
            weather_decision: dict[str, Any] | None = None
            if action["name"] == "night_start" and bool(config.get("weather_aware_enabled", False)):
                weather_decision = await self._weather_gate(config, now_local, force_refresh=True)
                state["last_weather_check"] = weather_decision
                if not weather_decision["proceed"]:
                    skip_status = (
                        "skipped_good_weather" if weather_decision.get("available") else "skipped_weather_unavailable"
                    )
                    run_data = {
                        "action": action["name"],
                        "trigger_time": action["trigger_time"],
                        "last_run_at_utc": datetime.utcnow().isoformat() + "Z",
                        "last_run_at_local": now_local.isoformat(),
                        "last_status": skip_status,
                        "last_error": weather_decision.get("error", ""),
                        "commands": [],
                        "weather": weather_decision,
                    }
                    markers[action["name"]] = marker
                    last_runs[action["name"]] = run_data
                    state.update({"markers": markers, "last_runs": last_runs})
                    self.db.set_setting(self.STATE_KEY, state)
                    self.db.record_audit_event(
                        "automation",
                        "night_tariff_automation_weather_skip",
                        "success" if weather_decision.get("available") else "failure",
                        weather_decision,
                    )
                    continue
            command_results: list[dict[str, str]] = []
            if action["name"] == "night_start":
                self._arm_revert(config, now=now_local)
                state = self._read_json_setting(self.STATE_KEY)
            run_data: dict[str, Any]
            failed_commands: list[dict[str, str]] = []
            for command in action["commands"]:
                try:
                    response = await self.poller.execute_command(
                        CommandRequest(
                            command=command,
                            payload={"source": "night_tariff_automation", "action": action["name"], "trigger_time": action["trigger_time"]},
                            actor="automation",
                        )
                    )
                    command_results.append({"command": command, "response": response, "status": "success"})
                except Exception as exc:
                    error = str(exc)
                    hint = ""
                    if command == "PCP00" and "NAK" in error.upper():
                        hint = "Inverter rejected PCP00 (Utility first). Select a different night charger priority supported by this inverter model."
                    command_results.append(
                        {
                            "command": command,
                            "response": "",
                            "status": "failure",
                            "error": error,
                            "hint": hint,
                        }
                    )
                    failed_commands.append({"command": command, "error": error, "hint": hint})

            if not failed_commands:
                run_data = {
                    "action": action["name"],
                    "trigger_time": action["trigger_time"],
                    "last_run_at_utc": datetime.utcnow().isoformat() + "Z",
                    "last_run_at_local": now_local.isoformat(),
                    "last_status": "success",
                    "last_error": "",
                    "commands": command_results,
                    "weather": weather_decision,
                }
                self.db.record_audit_event(
                    "automation",
                    f"night_tariff_automation_{action['name']}",
                    "success",
                    {
                        "trigger_time": action["trigger_time"],
                        "summer_time": is_summer,
                        "commands": command_results,
                        "weather": weather_decision,
                    },
                )
            else:
                error_text = "; ".join(
                    [f"{item['command']}: {item['error']}" for item in failed_commands]
                )
                run_data = {
                    "action": action["name"],
                    "trigger_time": action["trigger_time"],
                    "last_run_at_utc": datetime.utcnow().isoformat() + "Z",
                    "last_run_at_local": now_local.isoformat(),
                    "last_status": "failure",
                    "last_error": error_text,
                    "commands": command_results,
                    "weather": weather_decision,
                }
                self.db.record_audit_event(
                    "automation",
                    f"night_tariff_automation_{action['name']}",
                    "failure",
                    {
                        "trigger_time": action["trigger_time"],
                        "summer_time": is_summer,
                        "error": error_text,
                        "failed_commands": failed_commands,
                        "commands": command_results,
                        "weather": weather_decision,
                    },
                )

            if not failed_commands or action["name"] == "night_start":
                markers[action["name"]] = marker
            if action["name"] == "morning_revert":
                if failed_commands:
                    state.setdefault("pending_revert_at", now_local.replace(
                        hour=int(action["trigger_time"].split(":")[0]),
                        minute=int(action["trigger_time"].split(":")[1]), second=0, microsecond=0).isoformat())
                    state.setdefault("pending_revert_kind", "morning_revert")
                    state["revert_retry_at"] = (now_local + timedelta(minutes=1)).isoformat()
                else:
                    for due_action in self._resolve_due_actions(config, now_local, is_summer):
                        markers[due_action["name"]] = (
                            f"{due_action['name']}|{due_action.get('date', now_local.date().isoformat())}|{due_action['trigger_time']}"
                        )
                    for key in ("pending_revert_at", "pending_revert_kind", "revert_retry_at", "pending_charge_started_at"):
                        state.pop(key, None)
            last_runs[action["name"]] = run_data
            state.update({"markers": markers, "last_runs": last_runs})
            if weather_decision is not None:
                state["last_weather_check"] = weather_decision
            self.db.set_setting(self.STATE_KEY, state)

    async def _maybe_refresh_weather(
        self,
        config: dict[str, Any],
        state: dict[str, Any],
        now_local: datetime,
    ) -> bool:
        """Refresh every 90 minutes and before charging, without inverter writes."""
        if not bool(config.get("weather_aware_enabled", False)):
            return False
        interval = int(config["weather_refresh_interval_minutes"])
        slot_minute = (now_local.hour * 60 + now_local.minute) // interval * interval
        slot_label = f"{slot_minute // 60:02d}:{slot_minute % 60:02d}"
        marker = f"{now_local.date().isoformat()}|{slot_label}"
        evaluation_time = now_local
        reason = "scheduled_background"
        for trigger in self._weather_night_triggers(config, now_local):
            if trigger - timedelta(minutes=config["weather_pre_night_minutes"]) <= now_local < trigger:
                marker = f"pre_night|{trigger.isoformat()}"
                slot_label = (trigger - timedelta(minutes=config["weather_pre_night_minutes"])).strftime("%H:%M")
                evaluation_time = trigger
                reason = "before_night_trigger"
                break
        if state.get("weather_refresh_marker") == marker:
            return False

        last_attempt = self._parse_datetime(state.get("last_weather_refresh_attempt_at_utc"))
        now_utc = now_local.astimezone(timezone.utc)
        previous = state.get("last_weather_check") or {}
        hint = previous.get("retry_after_seconds")
        if (last_attempt is not None and isinstance(hint, (int, float)) and not isinstance(hint, bool)
                and 0 <= hint <= 86400 and now_utc - last_attempt < timedelta(seconds=hint)):
            return False
        if state.get("weather_refresh_attempt_marker") == marker and last_attempt is not None:
            if now_utc - last_attempt < self._weather_retry_delay(previous):
                return False

        result = await self._weather_gate(config, evaluation_time, force_refresh=True)
        checked_at = str(result.get("checked_at_utc") or datetime.now(timezone.utc).isoformat())
        result.update({
            "refresh_reason": reason,
            "refresh_slot_local": slot_label,
        })
        latest_state = self._read_json_setting(self.STATE_KEY)
        state.clear()
        state.update(latest_state)
        state["last_weather_check"] = result
        state["last_weather_refresh_attempt_at_utc"] = now_utc.isoformat()
        state["weather_refresh_attempt_marker"] = marker
        if bool(result.get("available", False)):
            state["weather_refresh_marker"] = marker
            state["last_weather_refresh_success_at_utc"] = checked_at
        else:
            result["next_retry_at_utc"] = (now_utc + self._weather_retry_delay(result)).isoformat()
        self.db.set_setting(self.STATE_KEY, state)
        return True

    @staticmethod
    def _weather_retry_delay(forecast: dict[str, Any]) -> timedelta:
        # Recognize previously persisted httpx 503 messages without rewriting
        # user state or waiting another 30 minutes after this update.
        legacy_transient = (forecast.get("provider") == "open-meteo" and re.search(
            r"(?:Server|Client) error ['\"](?:429|500|502|503|504)\b", str(forecast.get("error", ""))))
        delay = WEATHER_TRANSIENT_REFRESH_RETRY if forecast.get("retryable") or legacy_transient else WEATHER_REFRESH_RETRY
        hint = forecast.get("retry_after_seconds")
        if isinstance(hint, (int, float)) and not isinstance(hint, bool) and 0 <= hint <= 86400:
            delay = max(delay, timedelta(seconds=hint))
        return delay

    async def _weather_gate(
        self,
        config: dict[str, Any],
        now_local: datetime,
        *,
        force_refresh: bool,
    ) -> dict[str, Any]:
        location = str(config["weather_location"])
        failure_policy = str(config["weather_failure_policy"])
        try:
            forecast = await self._weather_service(config).evaluate(
                location=location,
                now_local=now_local,
                cloud_threshold=int(config["weather_cloud_threshold_percent"]),
                precipitation_threshold=int(config["weather_precipitation_threshold_percent"]),
                sunshine_threshold=float(config["weather_sunshine_threshold_hours"]),
                force_refresh=force_refresh,
            )
            return {
                **forecast,
                "enabled": bool(config.get("weather_aware_enabled", False)),
                "failure_policy": failure_policy,
                "proceed": bool(forecast.get("should_charge", False)),
                "automatic_refresh_interval_hours": config["weather_refresh_interval_minutes"] / 60,
                "pre_night_refresh_minutes": config["weather_pre_night_minutes"],
            }
        except (WeatherForecastError, ValueError) as exc:
            proceed = failure_policy == "charge"
            return {
                "available": False,
                "enabled": bool(config.get("weather_aware_enabled", False)),
                "provider": "open-meteo" if config["weather_provider"] == "open-meteo" else "wttr.in",
                "location": location,
                "request_url": getattr(exc, "request_url", None) or self._weather_service(config).request_url(location),
                "checked_at_utc": datetime.now(timezone.utc).isoformat(),
                "target_date": (now_local.date() if now_local.hour < 6 else now_local.date() + timedelta(days=1)).isoformat(),
                "should_charge": proceed,
                "decision": "charge" if proceed else "skip",
                "proceed": proceed,
                "failure_policy": failure_policy,
                "error": str(exc),
                "retryable": bool(getattr(exc, "retryable", False)),
                "retry_after_seconds": getattr(exc, "retry_after_seconds", None),
                "reasons": [
                    "weather provider unavailable; charging allowed by failure policy"
                    if proceed
                    else "weather provider unavailable; automatic charging skipped by failure policy"
                ],
                "automatic_refresh_interval_hours": config["weather_refresh_interval_minutes"] / 60,
                "pre_night_refresh_minutes": config["weather_pre_night_minutes"],
            }

    def _weather_service(self, config):
        return self.open_meteo if config.get("weather_provider") == "open-meteo" else self.weather

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _weather_night_triggers(config: dict[str, Any], now_local: datetime) -> list[datetime]:
        triggers = []
        for offset in (0, 1):
            day = now_local + timedelta(days=offset)
            key = "summer_trigger_time" if bool(day.dst()) else "winter_trigger_time"
            hour, minute = map(int, str(config[key]).split(":"))
            triggers.append(day.replace(hour=hour, minute=minute, second=0, microsecond=0))
        return triggers

    @classmethod
    def _next_weather_refresh_iso(cls, now_local: datetime, config: dict[str, Any] | None = None) -> str:
        midnight = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        interval = int(config["weather_refresh_interval_minutes"]) if config else 90
        candidates = [midnight + timedelta(minutes=minute) for minute in (*range(0, 1440, interval), 1440)]
        if config is not None:
            candidates.extend(trigger - timedelta(minutes=config["weather_pre_night_minutes"]) for trigger in cls._weather_night_triggers(config, now_local))
        return min(candidate for candidate in candidates if candidate > now_local).isoformat()

    def _resolve_due_actions(self, config: dict[str, Any], now_local: datetime, is_summer: bool) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []

        night_trigger = str(config["summer_trigger_time"] if is_summer else config["winter_trigger_time"])
        night_hour, night_minute = self._parse_time(night_trigger)
        minutes_since_night = now_local.hour * 60 + now_local.minute - (night_hour * 60 + night_minute)
        if 0 <= minutes_since_night < 5:
            night_output_priority = str(config.get("night_output_source_priority", "0"))
            night_charger_priority = str(config.get("night_charger_source_priority", "0"))
            night_ac_charging_current = int(config.get("night_ac_charging_current", 30))
            commands = self._build_night_start_commands(config)
            _LOGGER.info(
                "Night tariff trigger: output_priority=%s (%s), charger_priority=%s (%s), night_ac_charging_current=%s (%s)",
                night_output_priority,
                commands[0],
                night_charger_priority,
                commands[1],
                night_ac_charging_current,
                commands[2],
            )
            actions.append({
                "name": "night_start",
                "trigger_time": night_trigger,
                "commands": commands,
            })

        # Morning recovery is independent of night-start enablement and weather.
        # Catch up throughout the daytime window rather than requiring one exact minute.
        morning_trigger = str(config["summer_revert_time"] if is_summer else config["winter_revert_time"])
        morning_hour, morning_minute = self._parse_time(morning_trigger)
        current_minute = now_local.hour * 60 + now_local.minute
        morning_minutes = morning_hour * 60 + morning_minute
        night_minutes = night_hour * 60 + night_minute
        in_daytime = (morning_minutes <= current_minute < night_minutes if morning_minutes < night_minutes
                      else current_minute >= morning_minutes or current_minute < night_minutes)
        if in_daytime:
            actions = [action for action in actions if action["name"] != "night_start"]
            actions.append({
                "name": "morning_revert",
                "trigger_time": morning_trigger,
                "date": (now_local - timedelta(days=int(current_minute < morning_minutes))).date().isoformat(),
                "commands": self._morning_commands(config),
            })

        return actions

    @staticmethod
    def _morning_commands(config: dict[str, Any]) -> list[str]:
        return [OUTPUT_SOURCE_COMMANDS[str(config["morning_output_source_priority"])],
                CHARGER_SOURCE_COMMANDS[str(config["morning_charger_source_priority"])]]

    def _build_night_start_commands(self, config: dict[str, Any]) -> list[str]:
        night_output_priority = str(config.get("night_output_source_priority", "0"))
        night_charger_priority = str(config.get("night_charger_source_priority", "0"))
        night_ac_charging_current = int(config.get("night_ac_charging_current", 30))
        return [
            OUTPUT_SOURCE_COMMANDS.get(night_output_priority, "POP00"),
            CHARGER_SOURCE_COMMANDS.get(night_charger_priority, "PCP00"),
            build_utility_charging_current_command(night_ac_charging_current, self._inverter_model_id()),
        ]

    def _inverter_model_id(self) -> str | None:
        snapshot = getattr(self.poller, "latest_snapshot", None) or {}
        static_info = snapshot.get("static_info", {}) if isinstance(snapshot, dict) else {}
        return static_info.get("model_id") if isinstance(static_info, dict) else None

    async def _send_disabled_revert(self, reason: str) -> bool:
        _LOGGER.info("Night tariff automation disabled. Sending revert commands: POP02 (Solar Battery Utility) + PCP03 (Solar only)")
        errors = []
        for command in DISABLED_REVERT_COMMANDS:
            try:
                await self.poller.execute_command(
                    CommandRequest(
                        command=command,
                        payload={"source": "night_tariff_automation", "action": "automation_disabled_revert"},
                        actor="automation",
                    )
                )
            except Exception as exc:
                errors.append(f"{command}: {exc}")
        if not errors:
            self.db.record_audit_event(
                "automation",
                "night_tariff_automation_disabled_revert",
                "success",
                {"commands": DISABLED_REVERT_COMMANDS, "reason": reason},
            )
        else:
            error = "; ".join(errors)
            _LOGGER.error("Failed to send revert commands on automation disable: %s", error)
            self.db.record_audit_event(
                "automation",
                "night_tariff_automation_disabled_revert",
                "failure",
                {"error": error, "commands": DISABLED_REVERT_COMMANDS, "reason": reason},
            )
            return False
        return True

    def _read_json_setting(self, key: str) -> dict[str, Any]:
        raw = self.db.get_setting(key)
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def _normalize_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        merged = {**DEFAULT_NIGHT_TARIFF_AUTOMATION, **(payload or {})}
        timezone_name = str(merged.get("timezone") or "Europe/Sofia").strip() or "Europe/Sofia"
        self._safe_zoneinfo(timezone_name)
        summer_time = self._normalize_time(str(merged.get("summer_trigger_time") or "23:00"))
        winter_time = self._normalize_time(str(merged.get("winter_trigger_time") or "22:00"))
        night_output_priority = str(merged.get("night_output_source_priority") or "0")
        night_charger_priority = str(merged.get("night_charger_source_priority") or "0")
        night_ac_charging_current = int(merged.get("night_ac_charging_current") or 30)
        summer_revert_time = self._normalize_time(str(merged.get("summer_revert_time") or "07:00"))
        winter_revert_time = self._normalize_time(str(merged.get("winter_revert_time") or "07:00"))
        morning_output_priority = str(merged.get("morning_output_source_priority") or "1")
        morning_charger_priority = str(merged.get("morning_charger_source_priority") or "1")
        weather_location = self.weather.normalize_location(str(merged.get("weather_location") or "Sofia, Bulgaria"))
        weather_cloud_threshold = int(merged.get("weather_cloud_threshold_percent", 70))
        weather_precipitation_threshold = int(merged.get("weather_precipitation_threshold_percent", 60))
        weather_sunshine_threshold = float(merged.get("weather_sunshine_threshold_hours", 3.0))
        weather_failure_policy = str(merged.get("weather_failure_policy") or "skip").strip().lower()
        weather_provider = str(merged.get("weather_provider", "wttr"))
        if weather_provider not in {"wttr", "open-meteo"}:
            raise ValueError("weather_provider must be wttr or open-meteo")
        timing = {}
        for key, default, minimum, maximum in (
            ("weather_refresh_interval_minutes", 90, 15, 360),
            ("weather_pre_night_minutes", 5, 1, 60),
        ):
            value = merged.get(key, default)
            if isinstance(value, bool) or not str(value).isdigit() or not minimum <= int(value) <= maximum:
                raise ValueError(f"{key} must be a whole number between {minimum} and {maximum}")
            timing[key] = int(value)
        if night_output_priority not in OUTPUT_SOURCE_COMMANDS:
            raise ValueError("Unsupported night_output_source_priority")
        if night_charger_priority not in CHARGER_SOURCE_COMMANDS:
            raise ValueError("Unsupported night_charger_source_priority")
        if morning_output_priority not in OUTPUT_SOURCE_COMMANDS:
            raise ValueError("Unsupported morning_output_source_priority")
        if morning_charger_priority not in CHARGER_SOURCE_COMMANDS:
            raise ValueError("Unsupported morning_charger_source_priority")
        if night_ac_charging_current not in SUPPORTED_NIGHT_AC_CHARGING_CURRENTS:
            raise ValueError("night_ac_charging_current must be one of 2, 10, 20, 30 ... 150A")
        if weather_cloud_threshold < 0 or weather_cloud_threshold > 100:
            raise ValueError("weather_cloud_threshold_percent must be between 0 and 100")
        if weather_precipitation_threshold < 0 or weather_precipitation_threshold > 100:
            raise ValueError("weather_precipitation_threshold_percent must be between 0 and 100")
        if weather_sunshine_threshold < 0 or weather_sunshine_threshold > 24:
            raise ValueError("weather_sunshine_threshold_hours must be between 0 and 24")
        if weather_failure_policy not in {"skip", "charge"}:
            raise ValueError("weather_failure_policy must be skip or charge")
        if summer_revert_time == summer_time:
            raise ValueError("Summer revert time cannot match summer trigger time")
        if winter_revert_time == winter_time:
            raise ValueError("Winter revert time cannot match winter trigger time")
        return {
            "enabled": bool(merged.get("enabled", False)),
            "timezone": timezone_name,
            "summer_trigger_time": summer_time,
            "winter_trigger_time": winter_time,
            "night_output_source_priority": night_output_priority,
            "night_charger_source_priority": night_charger_priority,
            "night_ac_charging_current": night_ac_charging_current,
            "morning_revert_enabled": True,
            "summer_revert_time": summer_revert_time,
            "winter_revert_time": winter_revert_time,
            "morning_output_source_priority": morning_output_priority,
            "morning_charger_source_priority": morning_charger_priority,
            "weather_aware_enabled": bool(merged.get("weather_aware_enabled", False)),
            "weather_location": weather_location,
            "weather_cloud_threshold_percent": weather_cloud_threshold,
            "weather_precipitation_threshold_percent": weather_precipitation_threshold,
            "weather_sunshine_threshold_hours": round(weather_sunshine_threshold, 1),
            "weather_failure_policy": weather_failure_policy,
            "weather_provider": weather_provider,
            **timing,
        }

    def _normalize_time(self, value: str) -> str:
        hour, minute = self._parse_time(value)
        return f"{hour:02d}:{minute:02d}"

    def _parse_time(self, value: str) -> tuple[int, int]:
        text = str(value or "").strip()
        parts = text.split(":")
        if len(parts) != 2:
            raise ValueError("Time must be in HH:MM format")
        try:
            hour = int(parts[0])
            minute = int(parts[1])
        except ValueError as exc:
            raise ValueError("Time must be in HH:MM format") from exc
        if hour < 0 or hour > 23 or minute < 0 or minute > 59:
            raise ValueError("Time must be in HH:MM format")
        return hour, minute

    def _safe_zoneinfo(self, timezone_name: str) -> ZoneInfo:
        try:
            return ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown timezone: {timezone_name}") from exc

    def _next_trigger_iso(self, now_local: datetime, trigger: str) -> str:
        hour, minute = self._parse_time(trigger)
        candidate = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now_local:
            candidate = candidate + timedelta(days=1)
        return candidate.isoformat()
