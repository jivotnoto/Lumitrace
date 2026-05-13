from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from axpert_platform.core.models import CommandRequest


_LOGGER = logging.getLogger(__name__)


DEFAULT_NIGHT_TARIFF_AUTOMATION = {
    "enabled": False,
    "timezone": "Europe/Sofia",
    "summer_trigger_time": "23:00",
    "winter_trigger_time": "22:00",
    "night_output_source_priority": "0",
    "night_charger_source_priority": "0",
    "night_ac_charging_current": 30,
    "morning_revert_enabled": False,
    "summer_revert_time": "07:00",
    "winter_revert_time": "07:00",
    "morning_output_source_priority": "1",
    "morning_charger_source_priority": "1",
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


class NightTariffAutomationService:
    CONFIG_KEY = "automation_night_tariff"
    STATE_KEY = "automation_night_tariff_state"

    def __init__(self, db: Any, poller: Any):
        self.db = db
        self.poller = poller
        self._task: asyncio.Task | None = None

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
                ]
                if key in payload
            },
        }
        normalized = self._normalize_config(updated)
        self.db.set_setting(self.CONFIG_KEY, normalized)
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
        
        return {
            "config": config,
            "runtime": {
                "timezone": timezone_name,
                "is_summer_time": is_summer,
                "active_night_trigger_time": night_trigger,
                "active_morning_trigger_time": morning_trigger,
                "next_night_trigger_local": self._next_trigger_iso(now_local, night_trigger),
                "next_morning_trigger_local": self._next_trigger_iso(now_local, morning_trigger),
                "current_status_message": current_status_message,
                "night_output_description": f"{output_priority_labels.get(night_output_priority, 'Unknown')} ({OUTPUT_SOURCE_COMMANDS.get(night_output_priority, 'Unknown')})",
                "night_charger_description": f"{charger_priority_labels.get(night_charger_priority, 'Unknown')} ({CHARGER_SOURCE_COMMANDS.get(night_charger_priority, 'Unknown')})",
                "morning_output_description": f"{output_priority_labels.get(morning_output_priority, 'Unknown')} ({OUTPUT_SOURCE_COMMANDS.get(morning_output_priority, 'Unknown')})",
                "morning_charger_description": f"{charger_priority_labels.get(morning_charger_priority, 'Unknown')} ({CHARGER_SOURCE_COMMANDS.get(morning_charger_priority, 'Unknown')})",
                "last_runs": runtime_state.get("last_runs", {}),
            },
        }

    async def apply_disabled_revert(self, reason: str = "automation_disabled") -> bool:
        success = await self._send_disabled_revert(reason)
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
        config = self.read_config()
        state = self._read_json_setting(self.STATE_KEY)
        was_enabled = bool(state.get("was_enabled", False))
        is_enabled = bool(config.get("enabled", False))
        
        # When automation is disabled, send revert commands to safe defaults
        if was_enabled and not is_enabled:
            await self.apply_disabled_revert()
        
        # Store current enabled state for next check
        state["was_enabled"] = is_enabled
        self.db.set_setting(self.STATE_KEY, state)
        
        if not is_enabled:
            return

        timezone = self._safe_zoneinfo(str(config["timezone"]))
        now_local = datetime.now(tz=timezone)
        is_summer = bool(now_local.dst() and now_local.dst() != timedelta(0))
        _LOGGER.debug(f"Night tariff check: enabled={config.get('enabled')}, is_summer={is_summer}, night_output_prio={config.get('night_output_source_priority')}, night_charger_prio={config.get('night_charger_source_priority')}")
        actions = self._resolve_due_actions(config, now_local, is_summer)
        if not actions:
            return

        state = self._read_json_setting(self.STATE_KEY)
        markers = state.get("markers", {}) if isinstance(state.get("markers"), dict) else {}
        last_runs = state.get("last_runs", {}) if isinstance(state.get("last_runs"), dict) else {}

        for action in actions:
            marker = f"{action['name']}|{now_local.date().isoformat()}|{action['trigger_time']}"
            if str(markers.get(action["name"], "")) == marker:
                continue
            command_results: list[dict[str, str]] = []
            run_data: dict[str, Any]
            try:
                for command in action["commands"]:
                    response = await self.poller.execute_command(
                        CommandRequest(
                            command=command,
                            payload={"source": "night_tariff_automation", "action": action["name"], "trigger_time": action["trigger_time"]},
                            actor="automation",
                        )
                    )
                    command_results.append({"command": command, "response": response})
                run_data = {
                    "action": action["name"],
                    "trigger_time": action["trigger_time"],
                    "last_run_at_utc": datetime.utcnow().isoformat() + "Z",
                    "last_run_at_local": now_local.isoformat(),
                    "last_status": "success",
                    "last_error": "",
                    "commands": command_results,
                }
                self.db.record_audit_event(
                    "automation",
                    f"night_tariff_automation_{action['name']}",
                    "success",
                    {"trigger_time": action["trigger_time"], "summer_time": is_summer, "commands": command_results},
                )
            except Exception as exc:
                run_data = {
                    "action": action["name"],
                    "trigger_time": action["trigger_time"],
                    "last_run_at_utc": datetime.utcnow().isoformat() + "Z",
                    "last_run_at_local": now_local.isoformat(),
                    "last_status": "failure",
                    "last_error": str(exc),
                    "commands": command_results,
                }
                self.db.record_audit_event(
                    "automation",
                    f"night_tariff_automation_{action['name']}",
                    "failure",
                    {"trigger_time": action["trigger_time"], "summer_time": is_summer, "error": str(exc), "commands": command_results},
                )

            markers[action["name"]] = marker
            last_runs[action["name"]] = run_data
            self.db.set_setting(self.STATE_KEY, {"markers": markers, "last_runs": last_runs})

    def _resolve_due_actions(self, config: dict[str, Any], now_local: datetime, is_summer: bool) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []

        night_trigger = str(config["summer_trigger_time"] if is_summer else config["winter_trigger_time"])
        night_hour, night_minute = self._parse_time(night_trigger)
        if now_local.hour == night_hour and now_local.minute == night_minute:
            night_output_priority = str(config.get("night_output_source_priority", "0"))
            night_charger_priority = str(config.get("night_charger_source_priority", "0"))
            night_ac_charging_current = int(config.get("night_ac_charging_current", 30))
            output_cmd = OUTPUT_SOURCE_COMMANDS.get(night_output_priority, "POP00")
            charger_cmd = CHARGER_SOURCE_COMMANDS.get(night_charger_priority, "PCP00")
            ac_current_cmd = f"MUCHGC0{night_ac_charging_current:03d}"
            _LOGGER.info(
                "Night tariff trigger: output_priority=%s (%s), charger_priority=%s (%s), night_ac_charging_current=%s (%s)",
                night_output_priority,
                output_cmd,
                night_charger_priority,
                charger_cmd,
                night_ac_charging_current,
                ac_current_cmd,
            )
            actions.append({
                "name": "night_start",
                "trigger_time": night_trigger,
                "commands": [output_cmd, charger_cmd, ac_current_cmd],
            })

        if bool(config.get("morning_revert_enabled", False)):
            morning_trigger = str(config["summer_revert_time"] if is_summer else config["winter_revert_time"])
            morning_hour, morning_minute = self._parse_time(morning_trigger)
            if now_local.hour == morning_hour and now_local.minute == morning_minute:
                output_priority = str(config.get("morning_output_source_priority", "1"))
                charger_priority = str(config.get("morning_charger_source_priority", "1"))
                actions.append({
                    "name": "morning_revert",
                    "trigger_time": morning_trigger,
                    "commands": [
                        OUTPUT_SOURCE_COMMANDS[output_priority],
                        CHARGER_SOURCE_COMMANDS[charger_priority],
                    ],
                })

        return actions

    async def _send_disabled_revert(self, reason: str) -> bool:
        _LOGGER.info("Night tariff automation disabled. Sending revert commands: POP02 (Solar Battery Utility) + PCP03 (Solar only)")
        try:
            for command in DISABLED_REVERT_COMMANDS:
                await self.poller.execute_command(
                    CommandRequest(
                        command=command,
                        payload={"source": "night_tariff_automation", "action": "automation_disabled_revert"},
                        actor="automation",
                    )
                )
            self.db.record_audit_event(
                "automation",
                "night_tariff_automation_disabled_revert",
                "success",
                {"commands": DISABLED_REVERT_COMMANDS, "reason": reason},
            )
        except Exception as exc:
            _LOGGER.error(f"Failed to send revert commands on automation disable: {exc}")
            self.db.record_audit_event(
                "automation",
                "night_tariff_automation_disabled_revert",
                "failure",
                {"error": str(exc), "commands": DISABLED_REVERT_COMMANDS, "reason": reason},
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
        if night_output_priority not in OUTPUT_SOURCE_COMMANDS:
            raise ValueError("Unsupported night_output_source_priority")
        if night_charger_priority not in CHARGER_SOURCE_COMMANDS:
            raise ValueError("Unsupported night_charger_source_priority")
        if morning_output_priority not in OUTPUT_SOURCE_COMMANDS:
            raise ValueError("Unsupported morning_output_source_priority")
        if morning_charger_priority not in CHARGER_SOURCE_COMMANDS:
            raise ValueError("Unsupported morning_charger_source_priority")
        if night_ac_charging_current < 10 or night_ac_charging_current > 150:
            raise ValueError("night_ac_charging_current must be between 10 and 150")
        if night_ac_charging_current % 10 != 0:
            raise ValueError("night_ac_charging_current must be in 10A steps")
        if bool(merged.get("morning_revert_enabled", False)):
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
            "morning_revert_enabled": bool(merged.get("morning_revert_enabled", False)),
            "summer_revert_time": summer_revert_time,
            "winter_revert_time": winter_revert_time,
            "morning_output_source_priority": morning_output_priority,
            "morning_charger_source_priority": morning_charger_priority,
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
