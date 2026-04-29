import json
import unittest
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


if __name__ == "__main__":
    unittest.main()
