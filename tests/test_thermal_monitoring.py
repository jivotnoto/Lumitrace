import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from axpert_platform.backend.db import Database
from axpert_platform.backend.metrics import AppMetrics
from axpert_platform.backend.poller import PollingService


def warning_bits(*active: int) -> str:
    bits = ["0"] * 32
    for index in active:
        bits[index] = "1"
    return "".join(bits)


class ThermalAlertTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp_dir.name) / "axpert.db")
        self.db.initialize()
        self.poller = PollingService(
            client=Mock(),
            db=self.db,
            mqtt=Mock(),
            metrics=Mock(),
            scan_interval=2,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def evaluate(self, temperature: float, *, warnings: str | None = None) -> None:
        self.poller._evaluate_alert_events(
            {
                "metrics": {
                    "heat_sink_temperature": temperature,
                    "output_load_percent": 84,
                    "ac_output_active_power": 4200,
                },
                "alerts": {"warnings": warnings or warning_bits()},
            }
        )

    def test_thermal_guard_escalates_with_hysteresis_and_records_recovery(self) -> None:
        self.evaluate(66)
        self.evaluate(64)
        self.assertEqual(len(self.db.list_alert_events(include_dismissed=True)), 1)

        self.evaluate(76)
        open_event = self.db.get_open_alert_by_kind("inverter_temperature")
        self.assertIsNotNone(open_event)
        self.assertEqual(open_event["title"], "Critical inverter temperature")
        self.assertEqual(open_event["severity"], "error")
        self.assertIn("76.0 C", open_event["detail"])
        self.assertIn("load 84%", open_event["detail"])

        self.evaluate(59)
        self.assertIsNone(self.db.get_open_alert_by_kind("inverter_temperature"))
        events = self.db.list_alert_events(include_dismissed=True)
        self.assertEqual(events[0]["kind"], "inverter_temperature_recovered")
        self.assertIn("peaking at 76.0 C", events[0]["detail"])

    def test_firmware_over_temperature_alert_contains_live_context_and_fan_state(self) -> None:
        self.evaluate(72, warnings=warning_bits(9, 10))

        events = self.db.list_alert_events(include_dismissed=True)
        over_temperature = next(event for event in events if event["kind"] == "qpiws_bit_9")
        fan_locked = next(event for event in events if event["kind"] == "qpiws_bit_10")
        self.assertEqual(over_temperature["severity"], "error")
        self.assertIn("heat sink 72.0 C", over_temperature["detail"])
        self.assertIn("load 84%", over_temperature["detail"])
        self.assertIn("output 4200 W", over_temperature["detail"])
        self.assertIn("cooling fan is locked", over_temperature["detail"])
        self.assertIn("locked cooling fan", fan_locked["detail"])

    def test_first_poll_reconciles_stale_and_existing_firmware_alerts(self) -> None:
        stale_id = self.db.insert_alert_event(
            kind="qpiws_bit_9",
            title="Over temperature",
            detail="Old event",
            severity="error",
        )
        self.evaluate(58)
        events = self.db.list_alert_events(include_dismissed=True)
        stale_event = next(event for event in events if event["id"] == stale_id)
        self.assertIsNotNone(stale_event["resolved_at"])

        existing_id = self.db.insert_alert_event(
            kind="qpiws_bit_10",
            title="Fan locked",
            detail="Existing active event",
            severity="warn",
        )
        restarted_poller = PollingService(Mock(), self.db, Mock(), Mock(), 2)
        restarted_poller._evaluate_alert_events(
            {
                "metrics": {"heat_sink_temperature": 58},
                "alerts": {"warnings": warning_bits(10)},
            }
        )
        fan_events = [
            event for event in self.db.list_alert_events(include_dismissed=True)
            if event["kind"] == "qpiws_bit_10"
        ]
        self.assertEqual([event["id"] for event in fan_events], [existing_id])
        self.assertIsNone(fan_events[0]["resolved_at"])

    def test_prometheus_exposes_thermal_and_firmware_flags(self) -> None:
        metrics = AppMetrics()
        metrics.update(
            {
                "collected_at": "2026-09-03T10:00:00+00:00",
                "metrics": {"heat_sink_temperature": 76, "output_load_percent": 84},
                "alerts": {"warnings": warning_bits(9, 10), "mode": "B"},
                "static_info": {},
                "source": "usb",
                "stale": False,
            },
            {},
            scan_interval=2,
            mqtt_connected=True,
            last_error=None,
        )
        body = metrics.render().decode()

        self.assertIn('axpert_status{status="over_temperature"} 1.0', body)
        self.assertIn('axpert_status{status="fan_locked"} 1.0', body)
        self.assertIn('axpert_status{status="thermal_critical"} 1.0', body)
        self.assertIn('axpert_status{status="thermal_warning"} 0.0', body)


class ThermalDashboardTests(unittest.TestCase):
    def test_dashboard_is_valid_and_contains_expected_thermal_queries(self) -> None:
        dashboard_path = Path(__file__).parents[1] / "grafana" / "dashboards" / "thermal-load.json"
        dashboard = json.loads(dashboard_path.read_text(encoding="utf-8"))
        expressions = [
            target.get("expr", "")
            for panel in dashboard["panels"]
            for target in panel.get("targets", [])
        ]

        self.assertEqual(dashboard["uid"], "volmon-thermal")
        self.assertTrue(any('metric="heat_sink_temperature"' in expression for expression in expressions))
        self.assertTrue(any('metric="output_load_percent"' in expression for expression in expressions))
        self.assertTrue(any('status="over_temperature"' in expression for expression in expressions))
        self.assertTrue(any('status="fan_locked"' in expression for expression in expressions))


if __name__ == "__main__":
    unittest.main()
