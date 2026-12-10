import json
import unittest
import asyncio
from zoneinfo import ZoneInfo
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from axpert_platform.backend.automation import (
    NightTariffAutomationService,
    official_utility_charging_current_options,
    parse_charging_current_options,
)
from axpert_platform.backend.weather import WeatherForecastError
from axpert_platform.backend.poller import PollingService
from axpert_platform.core.commands import build_utility_charging_current_command
from axpert_platform.core.models import CommandRequest


class FakeSettingsDb:
    def __init__(self) -> None:
        self.settings: dict[str, str] = {}
        self.audit_events: list[tuple[str | None, str, str, dict]] = []

    def set_setting(self, key: str, value) -> None:
        self.settings[key] = value if isinstance(value, str) else json.dumps(value)

    def get_setting(self, key: str) -> str | None:
        return self.settings.get(key)

    def record_audit_event(self, actor: str | None, action: str, status: str, details: dict) -> None:
        self.audit_events.append((actor, action, status, details))


class NightTariffAutomationTests(unittest.IsolatedAsyncioTestCase):
    async def test_apply_current_during_charging_preserves_recovery(self):
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"),
                                 latest_snapshot={"static_info": {"model_id": "056"}})
        service = NightTariffAutomationService(db, poller)
        service._arm_revert(service.read_config())
        recovery = db.get_setting(service.STATE_KEY)
        config = service.read_config()
        result = await service.apply_charging_current(80, "admin")
        self.assertEqual(result["command"], "MUCHGC0080")
        self.assertEqual(poller.execute_command.await_count, 1)
        self.assertEqual(db.get_setting(service.STATE_KEY), recovery)
        config["night_ac_charging_current"] = 80
        self.assertEqual(service.read_config(), config)

    async def test_apply_current_rejects_invalid_values_and_failed_ack(self):
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="NAK"))
        service = NightTariffAutomationService(FakeSettingsDb(), poller)
        before = service.read_config()
        for value in (True, 0, 35, 151, 20.5, "80"):
            with self.assertRaises(ValueError):
                await service.apply_charging_current(value, "admin")
        poller.execute_command.assert_not_awaited()
        with self.assertRaises(RuntimeError):
            await service.apply_charging_current(80, "admin")
        self.assertEqual(service.read_config(), before)
        self.assertEqual(service.db.audit_events[-1][2], "failure")

    def test_changed_morning_time_updates_existing_manual_deadline(self):
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace())
        start = datetime(2026, 10, 4, 23, tzinfo=ZoneInfo("Europe/Sofia"))
        service._arm_revert(service.read_config(), now=start)
        service.update_config({"summer_revert_time": "03:00"})
        state = json.loads(service.db.get_setting(service.STATE_KEY))
        self.assertEqual(state["pending_revert_at"], "2026-10-05T03:00:00+03:00")

    async def test_morning_runs_before_weather_request(self):
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace())
        order = []
        async def run():
            order.append("commands")
        async def weather(*args):
            order.append("weather")
        service._maybe_run_locked = run
        service._maybe_refresh_weather = weather
        await service._maybe_run()
        self.assertEqual(order, ["commands", "weather"])

    async def test_failed_stop_retries_after_restart_with_sbu_and_solar_only(self):
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(side_effect=[RuntimeError("not applied"), "ACK", "ACK", "ACK"]))
        service = NightTariffAutomationService(db, poller)
        result = await service.stop_charging()
        self.assertEqual(result["status"], "partial_failure")
        state = json.loads(db.get_setting(service.STATE_KEY))
        self.assertEqual(state["pending_revert_kind"], "manual_stop")
        restarted = NightTariffAutomationService(db, poller)
        await restarted._maybe_run_locked(datetime.fromisoformat(state["revert_retry_at"]).astimezone(ZoneInfo("Europe/Sofia")))
        await restarted._maybe_run_locked(datetime.fromisoformat(state["revert_retry_at"]).astimezone(ZoneInfo("Europe/Sofia")))
        self.assertEqual([c.args[0].command for c in poller.execute_command.call_args_list], ["POP02", "PCP03", "POP02", "PCP03"])

    def test_revert_deadline_uses_next_days_dst_and_season(self):
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace())
        config = service.update_config({"summer_revert_time": "07:00", "winter_revert_time": "06:00"})
        service._arm_revert(config, now=datetime(2026, 10, 24, 23, tzinfo=ZoneInfo("Europe/Sofia")))
        due = json.loads(service.db.get_setting(service.STATE_KEY))["pending_revert_at"]
        self.assertEqual(due, "2026-10-25T06:00:00+02:00")

    async def test_concurrent_manual_start_and_stop_do_not_interleave(self):
        commands = []
        async def execute(request):
            commands.append(request.command)
            await asyncio.sleep(0)
            return "ACK"
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace(execute_command=execute))
        await asyncio.gather(service.charge_now(), service.stop_charging())
        self.assertEqual(commands, ["POP00", "PCP00", "MUCHGC030", "POP02", "PCP03"])

    def test_night_has_bounded_grace_but_cannot_start_in_daytime(self):
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace())
        config = service.read_config()
        late = service._resolve_due_actions(config, datetime(2026, 1, 1, 22, 3), False)
        self.assertEqual(late[0]["name"], "night_start")
        self.assertEqual(service._resolve_due_actions(config, datetime(2026, 1, 1, 22, 6), False), [])
        config["winter_revert_time"] = "22:02"
        self.assertEqual(service._resolve_due_actions(config, datetime(2026, 1, 1, 22, 3), False)[0]["name"], "morning_revert")

    async def test_morning_catches_up_when_disabled_and_runs_only_once(self):
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)
        service.update_config({"enabled": False, "morning_revert_enabled": False})
        now = datetime.fromisoformat("2026-10-05T08:15:00+03:00")
        await service._maybe_run_locked(now)
        await service._maybe_run_locked(now)
        self.assertEqual([c.args[0].command for c in poller.execute_command.call_args_list], ["POP02", "PCP03"])
        self.assertTrue(service.read_config()["morning_revert_enabled"])

    async def test_failed_morning_retries_after_restart_not_every_tick(self):
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(side_effect=[RuntimeError("offline"), "ACK", "ACK", "ACK"]))
        service = NightTariffAutomationService(db, poller)
        await service._maybe_run_locked(datetime.fromisoformat("2026-10-05T07:00:00+03:00"))
        restarted = NightTariffAutomationService(db, poller)
        await restarted._maybe_run_locked(datetime.fromisoformat("2026-10-05T07:00:20+03:00"))
        self.assertEqual(poller.execute_command.await_count, 2)
        await restarted._maybe_run_locked(datetime.fromisoformat("2026-10-05T07:01:01+03:00"))
        await restarted._maybe_run_locked(datetime.fromisoformat("2026-10-05T07:02:01+03:00"))
        self.assertEqual(poller.execute_command.await_count, 4)
        self.assertNotIn("pending_revert_at", json.loads(db.get_setting(service.STATE_KEY)))

    async def test_manual_start_arms_next_morning_even_without_schedule(self):
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)
        await service.charge_now()
        state = json.loads(db.get_setting(service.STATE_KEY))
        self.assertIn("pending_revert_at", state)
        due = datetime.fromisoformat(state["pending_revert_at"])
        restarted = NightTariffAutomationService(db, poller)
        await restarted._maybe_run_locked(due)
        self.assertEqual([c.args[0].command for c in poller.execute_command.call_args_list][-2:], ["POP02", "PCP03"])
        self.assertNotIn("pending_revert_at", json.loads(db.get_setting(service.STATE_KEY)))

    async def test_daytime_manual_start_not_undone_by_daily_catchup(self):
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)
        now = datetime.fromisoformat("2026-10-05T12:00:00+03:00")
        service._arm_revert(service.read_config(), now=now)
        await service._maybe_run_locked(now)
        poller.execute_command.assert_not_awaited()
        self.assertTrue(json.loads(db.get_setting(service.STATE_KEY))["pending_revert_at"].startswith("2026-10-06T07:"))

    async def test_weather_refresh_does_not_resurrect_cleared_pending_stop(self):
        db = FakeSettingsDb()
        service = NightTariffAutomationService(db, SimpleNamespace())
        config = service.update_config({"weather_aware_enabled": True})
        state = {"pending_revert_at": "2026-10-05T07:00:00+03:00"}
        service._weather_gate = AsyncMock(return_value={"available": True})
        await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-10-05T12:00:00+03:00"))
        self.assertNotIn("pending_revert_at", json.loads(db.get_setting(service.STATE_KEY)))

    async def test_priority_ack_requires_matching_settings_readback(self):
        service = object.__new__(PollingService)
        service.db = FakeSettingsDb()
        service.client = SimpleNamespace(execute_command=Mock(return_value="ACK"),
                                        read_rated_information=Mock(return_value={"output_source_priority": "0"}))
        with patch("axpert_platform.backend.poller.asyncio.sleep", new=AsyncMock()):
            with self.assertRaisesRegex(RuntimeError, "read back"):
                await service.execute_command(CommandRequest(command="POP02", payload={}, actor="test"))
        self.assertEqual(service.db.audit_events[-1][2], "failure")
        service.client.read_rated_information.return_value = {"output_source_priority": "2"}
        self.assertEqual(await service.execute_command(CommandRequest(command="POP02", payload={}, actor="test")), "ACK")

    def test_utility_current_command_uses_model_specific_width(self) -> None:
        self.assertEqual(build_utility_charging_current_command(20), "MUCHGC020")
        self.assertEqual(build_utility_charging_current_command(20, "056"), "MUCHGC0020")
        self.assertEqual(build_utility_charging_current_command(2, "(056"), "MUCHGC0002")

    def test_parse_charging_current_options_handles_padded_protocol_response(self) -> None:
        self.assertEqual(parse_charging_current_options("(002 010 020 030 150)"), [2, 10, 20, 30, 150])

    def test_official_utility_charging_current_options_keeps_two_amp_special_value(self) -> None:
        self.assertEqual(
            official_utility_charging_current_options([0, 2, 5, 10, 20, 35, 150, 160]),
            [2, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 130, 140, 150],
        )

    async def test_disable_reverts_to_solar_battery_utility_and_solar_only(self) -> None:
        db = FakeSettingsDb()
        db.set_setting(
            NightTariffAutomationService.CONFIG_KEY,
            {
                "enabled": False,
                "timezone": "Europe/Sofia",
            },
        )
        db.set_setting(NightTariffAutomationService.STATE_KEY, {"was_enabled": True})
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)

        await service._maybe_run()

        commands = [call.args[0].command for call in poller.execute_command.call_args_list]
        self.assertEqual(commands, ["POP02", "PCP03"])
        self.assertEqual(
            db.audit_events[-1],
            (
                "automation",
                "night_tariff_automation_disabled_revert",
                "success",
                {"commands": ["POP02", "PCP03"], "reason": "automation_disabled"},
            ),
        )

    async def test_manual_disabled_save_reverts_immediately_and_marks_state_disabled(self) -> None:
        db = FakeSettingsDb()
        db.set_setting(NightTariffAutomationService.STATE_KEY, {"was_enabled": True})
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)

        success = await service.apply_disabled_revert(reason="automation_disabled_manual_save")

        commands = [call.args[0].command for call in poller.execute_command.call_args_list]
        state = json.loads(db.get_setting(NightTariffAutomationService.STATE_KEY))
        self.assertTrue(success)
        self.assertEqual(commands, ["POP02", "PCP03"])
        self.assertFalse(state["was_enabled"])
        self.assertEqual(db.audit_events[-1][3]["reason"], "automation_disabled_manual_save")

    def test_night_trigger_adds_ac_charging_current_command_only_for_night(self) -> None:
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)

        config = service.read_config()
        config.update(
            {
                "summer_trigger_time": "23:00",
                "winter_trigger_time": "22:00",
                "night_output_source_priority": "0",
                "night_charger_source_priority": "0",
                "night_ac_charging_current": 120,
                "morning_revert_enabled": True,
                "summer_revert_time": "07:00",
                "winter_revert_time": "07:00",
                "morning_output_source_priority": "1",
                "morning_charger_source_priority": "1",
            }
        )

        now_night = datetime(2026, 1, 5, 22, 0)
        actions_night = service._resolve_due_actions(config, now_night, is_summer=False)
        self.assertEqual(len(actions_night), 1)
        self.assertEqual(actions_night[0]["name"], "night_start")
        self.assertEqual(actions_night[0]["commands"], ["POP00", "PCP00", "MUCHGC120"])

        now_morning = datetime(2026, 1, 6, 7, 0)
        actions_morning = service._resolve_due_actions(config, now_morning, is_summer=False)
        self.assertEqual(len(actions_morning), 1)
        self.assertEqual(actions_morning[0]["name"], "morning_revert")
        self.assertEqual(actions_morning[0]["commands"], ["POP01", "PCP01"])

    async def test_charge_now_uses_saved_night_ac_charging_current(self) -> None:
        db = FakeSettingsDb()
        db.set_setting(
            NightTariffAutomationService.CONFIG_KEY,
            {
                "night_output_source_priority": "2",
                "night_charger_source_priority": "2",
                "night_ac_charging_current": 80,
            },
        )
        poller = SimpleNamespace(
            execute_command=AsyncMock(return_value="ACK"),
            latest_snapshot={"static_info": {"model_id": "056"}},
        )
        service = NightTariffAutomationService(db, poller)

        result = await service.charge_now()

        commands = [call.args[0].command for call in poller.execute_command.call_args_list]
        self.assertEqual(commands, ["POP02", "PCP02", "MUCHGC0080"])
        self.assertEqual(result["status"], "success")
        self.assertEqual([item["command"] for item in result["commands"]], commands)

    async def test_charge_now_bypasses_weather_gate(self) -> None:
        db = FakeSettingsDb()
        db.set_setting(
            NightTariffAutomationService.CONFIG_KEY,
            {
                "weather_aware_enabled": True,
                "weather_location": "Sofia, Bulgaria",
                "night_ac_charging_current": 20,
            },
        )
        weather = SimpleNamespace(
            evaluate=AsyncMock(side_effect=AssertionError("weather must not be checked")),
            normalize_location=lambda value: value,
            request_url=lambda value: f"https://wttr.in/{value}?format=j1",
        )
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"), latest_snapshot={})
        service = NightTariffAutomationService(db, poller, weather=weather)

        result = await service.charge_now()

        self.assertEqual(result["status"], "success")
        weather.evaluate.assert_not_awaited()
        self.assertEqual(
            [call.args[0].command for call in poller.execute_command.call_args_list],
            ["POP00", "PCP00", "MUCHGC020"],
        )

    async def test_weather_gate_skips_when_tomorrow_is_good(self) -> None:
        db = FakeSettingsDb()
        forecast = {
            "available": True,
            "should_charge": False,
            "decision": "skip",
            "reasons": ["forecast is above the configured solar-weather thresholds"],
        }
        weather = SimpleNamespace(
            evaluate=AsyncMock(return_value=forecast),
            normalize_location=lambda value: value,
            request_url=lambda value: f"https://wttr.in/{value}?format=j1",
        )
        service = NightTariffAutomationService(db, SimpleNamespace(), weather=weather)
        config = service.update_config({"weather_aware_enabled": True})

        result = await service._weather_gate(
            config,
            datetime(2026, 9, 21, 22, 0),
            force_refresh=False,
        )

        self.assertFalse(result["proceed"])
        self.assertEqual(result["decision"], "skip")

    async def test_weather_failure_policy_can_skip_or_charge(self) -> None:
        db = FakeSettingsDb()
        weather = SimpleNamespace(
            evaluate=AsyncMock(side_effect=WeatherForecastError("provider unavailable")),
            normalize_location=lambda value: value,
            request_url=lambda value: f"https://wttr.in/{value}?format=j1",
        )
        service = NightTariffAutomationService(db, SimpleNamespace(), weather=weather)

        skip = await service._weather_gate(
            service.update_config({"weather_aware_enabled": True, "weather_failure_policy": "skip"}),
            datetime(2026, 9, 21, 22, 0),
            force_refresh=False,
        )
        charge = await service._weather_gate(
            service.update_config({"weather_aware_enabled": True, "weather_failure_policy": "charge"}),
            datetime(2026, 9, 21, 22, 0),
            force_refresh=False,
        )

        self.assertFalse(skip["proceed"])
        self.assertTrue(charge["proceed"])

    async def test_weather_forecast_refreshes_in_ninety_minute_slots_without_inverter_commands(self) -> None:
        db = FakeSettingsDb()
        forecast = {"available": True, "should_charge": False, "checked_at_utc": "2026-09-22T04:00:00+00:00"}
        weather = SimpleNamespace(
            evaluate=AsyncMock(return_value=forecast),
            normalize_location=lambda value: value,
            request_url=lambda value: f"https://wttr.in/{value}?format=j1",
        )
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"), latest_snapshot={})
        service = NightTariffAutomationService(db, poller, weather=weather)
        config = service.update_config({"enabled": True, "weather_aware_enabled": True})
        state: dict = {}

        first = await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-09-22T07:15:00+03:00"))
        duplicate = await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-09-22T07:29:59+03:00"))
        second = await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-09-22T12:00:00+03:00"))

        self.assertTrue(first)
        self.assertFalse(duplicate)
        self.assertTrue(second)
        self.assertEqual(weather.evaluate.await_count, 2)
        self.assertTrue(all(call.kwargs["force_refresh"] for call in weather.evaluate.await_args_list))
        poller.execute_command.assert_not_awaited()
        saved = json.loads(db.get_setting(NightTariffAutomationService.STATE_KEY))
        self.assertEqual(saved["weather_refresh_marker"], "2026-09-22|12:00")
        self.assertEqual(saved["last_weather_check"]["refresh_reason"], "scheduled_background")

    async def test_failed_scheduled_weather_refresh_retries_after_thirty_minutes(self) -> None:
        db = FakeSettingsDb()
        weather = SimpleNamespace(
            evaluate=AsyncMock(side_effect=WeatherForecastError("provider unavailable")),
            normalize_location=lambda value: value,
            request_url=lambda value: f"https://wttr.in/{value}?format=j1",
        )
        service = NightTariffAutomationService(db, SimpleNamespace(), weather=weather)
        config = service.update_config({"weather_aware_enabled": True})
        state: dict = {}

        first = await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-09-22T06:00:00+03:00"))
        too_soon = await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-09-22T06:29:59+03:00"))
        retry = await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-09-22T06:30:00+03:00"))

        self.assertTrue(first)
        self.assertFalse(too_soon)
        self.assertTrue(retry)
        self.assertEqual(weather.evaluate.await_count, 2)
        self.assertNotIn("weather_refresh_marker", state)

    async def test_disabled_weather_does_not_run_scheduled_refresh(self) -> None:
        db = FakeSettingsDb()
        weather = SimpleNamespace(evaluate=AsyncMock(), normalize_location=lambda value: value,
                                  request_url=lambda value: f"https://wttr.in/{value}?format=j1")
        service = NightTariffAutomationService(db, SimpleNamespace(), weather=weather)

        refreshed = await service._maybe_refresh_weather(
            service.read_config(), {}, datetime.fromisoformat("2026-09-22T12:00:00+03:00")
        )

        self.assertFalse(refreshed)
        weather.evaluate.assert_not_awaited()

    async def test_transient_forecast_failure_retries_in_five_minutes_without_charging(self):
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock())
        service = NightTariffAutomationService(db, poller)
        config = service.update_config({"weather_aware_enabled": True, "weather_refresh_interval_minutes": 60})
        service._weather_gate = AsyncMock(side_effect=[
            {"available": False, "retryable": True, "proceed": False},
            {"available": True, "should_charge": True},
        ])
        state = {"pending_revert_at": "2026-11-03T06:00:00+02:00"}
        db.set_setting(service.STATE_KEY, state)
        self.assertTrue(await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-11-02T17:00:00+02:00")))
        self.assertEqual(state["last_weather_check"]["next_retry_at_utc"], "2026-11-02T15:05:00+00:00")
        self.assertFalse(await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-11-02T17:04:59+02:00")))
        self.assertTrue(await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-11-02T17:05:00+02:00")))
        self.assertEqual(service._weather_gate.await_count, 2)
        self.assertEqual(state["pending_revert_at"], "2026-11-03T06:00:00+02:00")
        self.assertNotIn("next_retry_at_utc", state["last_weather_check"])
        poller.execute_command.assert_not_awaited()

    def test_legacy_503_state_recovers_without_data_migration(self):
        legacy = {"provider": "open-meteo", "error": "Open-Meteo request failed: Server error '503 Service Unavailable' for url 'https://api.open-meteo.com'"}
        self.assertEqual(NightTariffAutomationService._weather_retry_delay(legacy).total_seconds(), 300)
        self.assertEqual(NightTariffAutomationService._weather_retry_delay({"error": "invalid data"}).total_seconds(), 1800)

    async def test_provider_retry_after_is_honored_across_background_slots(self):
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace())
        config = service.update_config({"weather_aware_enabled": True, "weather_refresh_interval_minutes": 60})
        state = {"last_weather_refresh_attempt_at_utc": "2026-11-02T15:59:00+00:00",
                 "weather_refresh_attempt_marker": "2026-11-02|17:00",
                 "last_weather_check": {"available": False, "retryable": True, "retry_after_seconds": 600}}
        service._weather_gate = AsyncMock(return_value={"available": True})
        self.assertFalse(await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-11-02T18:00:00+02:00")))
        service._weather_gate.assert_not_awaited()
        self.assertTrue(await service._maybe_refresh_weather(config, state, datetime.fromisoformat("2026-11-02T18:09:00+02:00")))

    async def test_transient_error_metadata_keeps_existing_failure_policy(self):
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace())
        url = "https://api.open-meteo.com/v1/forecast?latitude=42.6&longitude=23.0"
        service.open_meteo.evaluate = AsyncMock(side_effect=WeatherForecastError(
            "Open-Meteo temporarily unavailable (HTTP 503)", retryable=True, request_url=url))
        for policy, proceed in [("skip", False), ("charge", True)]:
            config = service.update_config({"weather_aware_enabled": True, "weather_provider": "open-meteo",
                                            "weather_failure_policy": policy})
            result = await service._weather_gate(config, datetime.fromisoformat("2026-11-02T22:00:00+02:00"), force_refresh=True)
            self.assertEqual(result["request_url"], url)
            self.assertTrue(result["retryable"])
            self.assertEqual(result["proceed"], proceed)
            self.assertEqual(result["failure_policy"], policy)

    def test_next_weather_refresh_uses_ninety_minute_slots(self) -> None:
        self.assertEqual(
            NightTariffAutomationService._next_weather_refresh_iso(datetime.fromisoformat("2026-09-22T05:59:00+03:00")),
            "2026-09-22T06:00:00+03:00",
        )
        self.assertEqual(
            NightTariffAutomationService._next_weather_refresh_iso(datetime.fromisoformat("2026-09-22T18:00:00+03:00")),
            "2026-09-22T19:30:00+03:00",
        )

    async def test_pre_night_refresh_overrides_retry_and_uses_trigger_day(self) -> None:
        weather = SimpleNamespace(evaluate=AsyncMock(return_value={"available": True, "should_charge": False}),
                                  normalize_location=lambda value: value, request_url=lambda value: value)
        poller = SimpleNamespace(execute_command=AsyncMock())
        service = NightTariffAutomationService(FakeSettingsDb(), poller, weather=weather)
        config = service.update_config({"weather_aware_enabled": True, "winter_trigger_time": "06:02"})
        state = {"weather_refresh_attempt_marker": "2026-09-22|04:30",
                 "last_weather_refresh_attempt_at_utc": "2026-09-22T05:56:00+00:00"}
        now = datetime.fromisoformat("2026-09-22T05:57:00+00:00")
        self.assertTrue(await service._maybe_refresh_weather(config, state, now))
        self.assertEqual(weather.evaluate.await_args.kwargs["now_local"].hour, 6)
        self.assertFalse(await service._maybe_refresh_weather(config, state, now))
        self.assertEqual(state["last_weather_check"]["refresh_reason"], "before_night_trigger")
        poller.execute_command.assert_not_awaited()

    def test_configurable_weather_timing_and_midnight_precheck(self) -> None:
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace())
        config = service.update_config({"weather_refresh_interval_minutes": 120,
                                        "weather_pre_night_minutes": 10, "winter_trigger_time": "00:02"})
        now = datetime.fromisoformat("2026-09-22T23:45:00+00:00")
        self.assertEqual(service._next_weather_refresh_iso(now, config), "2026-09-22T23:52:00+00:00")
        self.assertEqual(service.read_config()["weather_refresh_interval_minutes"], 120)
        for key, value in [("weather_refresh_interval_minutes", 0), ("weather_refresh_interval_minutes", 361),
                           ("weather_pre_night_minutes", 61), ("weather_pre_night_minutes", 1.5)]:
            with self.assertRaises(ValueError):
                service.update_config({key: value})

    async def test_provider_selection_preserves_default_and_routes_failures(self) -> None:
        service = NightTariffAutomationService(FakeSettingsDb(), SimpleNamespace())
        self.assertEqual(service.read_config()["weather_provider"], "wttr")
        config = service.update_config({"weather_provider": "open-meteo"})
        service.open_meteo.evaluate = AsyncMock(side_effect=WeatherForecastError("offline"))
        result = await service._weather_gate(config, datetime(2026, 9, 25, 23), force_refresh=True)
        self.assertEqual(result["provider"], "open-meteo")
        self.assertFalse(result["proceed"])
        service.open_meteo.evaluate.assert_awaited_once()
        with self.assertRaises(ValueError):
            service.update_config({"weather_provider": "unknown"})

    def test_weather_configuration_change_invalidates_current_refresh_slot(self) -> None:
        db = FakeSettingsDb()
        db.set_setting(NightTariffAutomationService.STATE_KEY, {
            "weather_refresh_marker": "2026-09-22|12:00",
            "weather_refresh_attempt_marker": "2026-09-22|12:00",
            "last_weather_refresh_attempt_at_utc": "2026-09-22T09:00:00+00:00",
            "last_weather_check": {"location": "Sofia, Bulgaria"},
        })
        service = NightTariffAutomationService(db, SimpleNamespace())

        service.update_config({"weather_location": "Blagoevgrad, Bulgaria"})

        state = json.loads(db.get_setting(NightTariffAutomationService.STATE_KEY))
        self.assertNotIn("weather_refresh_marker", state)
        self.assertNotIn("weather_refresh_attempt_marker", state)
        self.assertIn("last_weather_check", state)

    def test_night_trigger_and_charge_now_share_command_builder(self) -> None:
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)
        config = service.update_config(
            {
                "winter_trigger_time": "22:00",
                "night_output_source_priority": "1",
                "night_charger_source_priority": "2",
                "night_ac_charging_current": 80,
            }
        )

        actions = service._resolve_due_actions(config, datetime(2026, 1, 5, 22, 0), is_summer=False)

        self.assertEqual(service._build_night_start_commands(config), ["POP01", "PCP02", "MUCHGC080"])
        self.assertEqual(actions[0]["commands"], service._build_night_start_commands(config))

    def test_night_ac_charging_current_validation_accepts_official_values(self) -> None:
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)

        minimum = service.update_config({"night_ac_charging_current": 2})
        low_step = service.update_config({"night_ac_charging_current": 10})
        maximum = service.update_config({"night_ac_charging_current": 150})
        self.assertEqual(minimum["night_ac_charging_current"], 2)
        self.assertEqual(low_step["night_ac_charging_current"], 10)
        self.assertEqual(maximum["night_ac_charging_current"], 150)
        self.assertEqual(service._build_night_start_commands(minimum)[2], "MUCHGC002")

    async def test_utility_current_readback_retries_transient_qpiri_values(self) -> None:
        service = object.__new__(PollingService)
        service.client = SimpleNamespace(
            read_rated_information=Mock(
                side_effect=[
                    {"max_ac_charging_current": 139},
                    {"max_ac_charging_current": 10},
                    {"max_ac_charging_current": 20},
                ]
            )
        )

        verified = await service.verify_utility_charging_current(20, attempts=3, delay_seconds=0)

        self.assertEqual(verified, 20)

    async def test_ack_with_wrong_utility_current_readback_is_failure(self) -> None:
        db = FakeSettingsDb()
        service = object.__new__(PollingService)
        service.db = db
        service.client = SimpleNamespace(
            execute_command=Mock(return_value="ACK"),
            read_rated_information=Mock(return_value={"max_ac_charging_current": 10}),
        )

        with self.assertRaisesRegex(RuntimeError, "read back 10A instead of 20A"):
            await service.execute_command(
                CommandRequest(command="MUCHGC0020", payload={"source": "test"}, actor="automation")
            )

        self.assertEqual(db.audit_events[-1][1:3], ("MUCHGC0020", "failure"))

    def test_night_ac_charging_current_validation_rejects_invalid_values(self) -> None:
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)

        with self.assertRaisesRegex(ValueError, "one of 2, 10"):
            service.update_config({"night_ac_charging_current": 1})
        with self.assertRaisesRegex(ValueError, "one of 2, 10"):
            service.update_config({"night_ac_charging_current": 9})
        with self.assertRaisesRegex(ValueError, "one of 2, 10"):
            service.update_config({"night_ac_charging_current": 151})
        with self.assertRaisesRegex(ValueError, "one of 2, 10"):
            service.update_config({"night_ac_charging_current": 35})


if __name__ == "__main__":
    unittest.main()
