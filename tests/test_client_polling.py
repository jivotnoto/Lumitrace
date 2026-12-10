import unittest
from unittest.mock import AsyncMock, Mock, patch

from axpert_platform.backend.poller import PollingService
from axpert_platform.core.client import AxpertClient
from axpert_platform.core.models import CommandRequest


RATED = "230.0 50.0 230.0 50.0 5000 5000 48.0 54.0 42.0 42.0 56.4 54.0 2 60 120 01 02 03 00 10"
LIVE = "233.0 50.0 230.0 50.0 0046 0002 000 371 53.20 001 080 0026 0001 089.9 53.13 00000 00110110 00 00 00123"


class ClientPollingTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.clock = patch("axpert_platform.core.client.monotonic", side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.responses = {"QVFW": "VERFW:00078.11", "QGMN": "056", "QPIRI": RATED,
                          "QPIGS": LIVE, "QPIGS2": "00.4 089.9 00043", "QPIWS": "00000000", "QMOD": "B"}
        self.protocol = Mock()
        self.protocol.send_command.side_effect = self.send
        self.client = AxpertClient(self.protocol)

    def send(self, command):
        result = self.responses.get(command, "ACK")
        if isinstance(result, Exception):
            raise result
        return result

    def commands(self):
        return [call.args[0] for call in self.protocol.send_command.call_args_list]

    def warm_up(self):
        snapshot = self.client.read_snapshot()
        self.protocol.send_command.reset_mock()
        return snapshot

    def test_initial_snapshot_queries_settings_only_once(self):
        snapshot = self.client.read_snapshot()
        self.assertEqual(self.commands(), ["QVFW", "QGMN", "QPIRI", "QPIWS", "QMOD", "QPIGS", "QPIGS2"])
        self.assertEqual(snapshot.metrics["pv_total_power"], 166)
        self.assertEqual(snapshot.alerts.mode, "B")

    def test_normal_cycle_reads_both_live_strings_not_cached_battery(self):
        self.warm_up()
        self.responses["QPIGS"] = LIVE.replace("080", "079")
        self.now = 1
        snapshot = self.client.read_snapshot()
        self.assertEqual(self.commands(), ["QPIGS", "QPIGS2"])
        self.assertEqual(snapshot.metrics["battery_capacity"], 79)

    def test_due_status_reads_are_staggered_and_settings_do_not_starve(self):
        self.warm_up()
        seen = []
        for second in [5, 6, 7, 10, 11, 15, 16, 20, 21, 25, 26, 30, 31, 32]:
            self.now = second
            self.protocol.send_command.reset_mock()
            self.client.read_snapshot()
            auxiliary = [command for command in self.commands() if command not in {"QPIGS", "QPIGS2"}]
            self.assertLessEqual(len(auxiliary), 1)
            seen.extend((second, command) for command in auxiliary)
            self.assertEqual(self.commands()[-2:], ["QPIGS", "QPIGS2"])
        self.assertIn((5, "QPIWS"), seen)
        self.assertIn((6, "QMOD"), seen)
        self.assertTrue(any(command == "QPIRI" and second <= 32 for second, command in seen))

    def test_warning_and_mode_changes_reach_snapshot(self):
        self.warm_up()
        self.responses.update(QPIWS="00000001", QMOD="L")
        self.now = 5
        self.assertEqual(self.client.read_snapshot().alerts.warnings, "00000001")
        self.now = 6
        self.assertEqual(self.client.read_snapshot().alerts.mode, "L")

    def test_long_poll_gap_catches_up_all_due_information(self):
        self.warm_up()
        self.now = 60
        self.responses.update(QPIWS="00000001", QMOD="L", QPIRI=RATED.replace("2 60 120", "2 80 120"))
        snapshot = self.client.read_snapshot()
        self.assertEqual(self.commands(), ["QPIWS", "QMOD", "QPIRI", "QPIGS", "QPIGS2"])
        self.assertEqual(snapshot.alerts.warnings, "00000001")
        self.assertEqual(snapshot.alerts.mode, "L")
        self.assertEqual(snapshot.metrics["max_ac_charging_current"], 80)

    def test_explicit_settings_reads_are_always_fresh_and_update_snapshot_cache(self):
        old = self.warm_up()
        self.responses["QPIRI"] = RATED.replace("2 60 120", "2 80 120")
        self.assertEqual(self.client.read_rated_information()["max_ac_charging_current"], 80)
        self.responses["QPIRI"] = RATED.replace("2 60 120", "2 40 120")
        self.assertEqual(self.client.read_rated_information()["max_ac_charging_current"], 40)
        self.assertEqual(self.commands(), ["QPIRI", "QPIRI"])
        new = self.client.read_snapshot()
        self.assertEqual(new.metrics["max_ac_charging_current"], 40)
        self.assertEqual(old.static_info.rated_information["max_ac_charging_current"], 60)

    def test_periodic_settings_refresh_sees_external_changes(self):
        self.warm_up()
        self.responses["QPIRI"] = RATED.replace("2 60 120", "2 80 120")
        for second in [30, 31, 32]:
            self.now = second
            snapshot = self.client.read_snapshot()
        self.assertEqual(snapshot.metrics["max_ac_charging_current"], 80)
        self.assertEqual(self.commands().count("QPIRI"), 1)

    def test_writes_invalidate_settings_and_mode_even_after_error(self):
        for result in ["ACK", RuntimeError("Lost write response")]:
            with self.subTest(result=result):
                self.warm_up()
                self.responses["MUCHGC0080"] = result
                if isinstance(result, Exception):
                    with self.assertRaises(RuntimeError):
                        self.client.execute_command(CommandRequest("MUCHGC0080"))
                else:
                    self.assertEqual(self.client.execute_command(CommandRequest("MUCHGC0080")), "ACK")
                self.responses.update(QPIRI=RATED.replace("2 60 120", "2 80 120"), QMOD="L")
                self.protocol.send_command.reset_mock()
                snapshot = self.client.read_snapshot()
                self.assertIn("QPIRI", self.commands())
                self.assertIn("QMOD", self.commands())
                self.assertEqual(snapshot.metrics["max_ac_charging_current"], 80)
                self.assertEqual(snapshot.alerts.mode, "L")

    def test_zero_night_pv2_is_valid_and_never_retried(self):
        self.warm_up()
        self.responses["QPIGS2"] = "00.0 000.0 00000"
        snapshot = self.client.read_snapshot()
        self.assertEqual(self.commands().count("QPIGS2"), 1)
        self.assertEqual(snapshot.metrics["pv2_input_voltage"], 0)
        self.assertEqual(snapshot.metrics["pv2_charging_power"], 0)

    def test_read_only_option_queries_do_not_invalidate_settings(self):
        self.warm_up()
        self.client.execute_command(CommandRequest("QMUCHGCR"))
        self.protocol.send_command.reset_mock()
        self.client.read_snapshot()
        self.assertEqual(self.commands(), ["QPIGS", "QPIGS2"])

    def test_legacy_two_field_pv2_uses_fresh_power_without_extra_probes(self):
        self.warm_up()
        self.responses["QPIGS2"] = "00.5 00045"
        snapshot = self.client.read_snapshot()
        self.assertEqual(self.commands(), ["QPIGS", "QPIGS2"])
        self.assertEqual(snapshot.metrics["pv2_charging_power"], 45)
        self.assertEqual(snapshot.metrics["pv2_input_voltage"], 89.9)

    def test_unsupported_pv2_probe_backs_off_and_recovers(self):
        self.responses["QPIGS2"] = RuntimeError('Command "QPIGS2" was rejected by the inverter (NAK)')
        self.warm_up()
        self.client.read_snapshot()
        self.assertNotIn("QPIGS2", self.commands())
        self.responses["QPIGS2"] = "00.4 089.9 00043"
        self.now = 300
        self.assertEqual(self.client.read_snapshot().metrics["pv2_charging_power"], 43)

    def test_supported_pv2_failure_is_not_reported_as_zero_generation(self):
        self.warm_up()
        self.responses["QPIGS2"] = RuntimeError("Invalid QPIGS2 checksum")
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self.client.read_snapshot()

    def test_transient_initial_pv2_error_is_not_cached_as_unsupported(self):
        self.responses["QPIGS2"] = RuntimeError("Invalid QPIGS2 checksum")
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self.client.read_snapshot()
        self.responses["QPIGS2"] = "00.4 089.9 00043"
        self.assertEqual(self.client.read_snapshot().metrics["pv2_charging_power"], 43)

    def test_failed_background_read_does_not_renew_timestamp(self):
        self.warm_up()
        self.now = 5
        self.responses["QPIWS"] = RuntimeError("USB disconnected")
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            self.client.read_snapshot()
        self.assertEqual(self.client._warnings_read_at, 0)
        self.responses["QPIWS"] = "00000001"
        self.assertEqual(self.client.read_snapshot().alerts.warnings, "00000001")


class CachedClientVerificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_priority_and_current_verification_never_use_cached_settings(self):
        for command in ["MUCHGC0080", "POP00", "PCP02"]:
            with self.subTest(command=command):
                protocol = Mock()
                replies = {"QVFW": "VERFW:00078.11", "QGMN": "056", "QPIRI": RATED,
                           "QPIGS": LIVE, "QPIGS2": "00.4 089.9 00043", "QPIWS": "00000000", "QMOD": "B"}
                protocol.send_command.side_effect = lambda cmd: replies.get(cmd, "ACK")
                client = AxpertClient(protocol)
                client.read_snapshot()
                protocol.send_command.reset_mock()
                service = object.__new__(PollingService)
                service.client = client
                service.db = Mock()
                with patch("axpert_platform.backend.poller.asyncio.sleep", new=AsyncMock()):
                    with self.assertRaisesRegex(RuntimeError, "read back"):
                        await service.execute_command(CommandRequest(command))
                commands = [call.args[0] for call in protocol.send_command.call_args_list]
                self.assertEqual(commands, [command] + ["QPIRI"] * 4)
                service.db.record_audit_event.assert_called_once()
