import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from axpert_platform.backend.automation import NightTariffAutomationService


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
        self.assertEqual(actions_night[0]["commands"], ["POP00", "PCP00", "MUCHGC0120"])

        now_morning = datetime(2026, 1, 6, 7, 0)
        actions_morning = service._resolve_due_actions(config, now_morning, is_summer=False)
        self.assertEqual(len(actions_morning), 1)
        self.assertEqual(actions_morning[0]["name"], "morning_revert")
        self.assertEqual(actions_morning[0]["commands"], ["POP01", "PCP01"])

    def test_night_ac_charging_current_validation_accepts_range_and_step(self) -> None:
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)

        minimum = service.update_config({"night_ac_charging_current": 10})
        maximum = service.update_config({"night_ac_charging_current": 150})
        self.assertEqual(minimum["night_ac_charging_current"], 10)
        self.assertEqual(maximum["night_ac_charging_current"], 150)

    def test_night_ac_charging_current_validation_rejects_invalid_values(self) -> None:
        db = FakeSettingsDb()
        poller = SimpleNamespace(execute_command=AsyncMock(return_value="ACK"))
        service = NightTariffAutomationService(db, poller)

        with self.assertRaisesRegex(ValueError, "between 10 and 150"):
            service.update_config({"night_ac_charging_current": 9})
        with self.assertRaisesRegex(ValueError, "between 10 and 150"):
            service.update_config({"night_ac_charging_current": 151})
        with self.assertRaisesRegex(ValueError, "10A steps"):
            service.update_config({"night_ac_charging_current": 35})


if __name__ == "__main__":
    unittest.main()
