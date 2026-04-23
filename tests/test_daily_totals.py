import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

from axpert_platform.backend.db import Database
from axpert_platform.backend.poller import PollingService


class DailyTotalsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp_dir.name) / "axpert.db")
        self.db.initialize()
        self.db.set_setting("automation_night_tariff", {"timezone": "Europe/Sofia"})
        self.poller = PollingService(
            client=Mock(),
            db=self.db,
            mqtt=Mock(),
            metrics=Mock(),
            scan_interval=2,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _store_power_sample(self, collected_at, watts: float) -> None:
        self.db.store_sample(
            collected_at=collected_at.isoformat(),
            metrics={
                "pv_total_power": watts,
                "pv_power": watts,
                "ac_output_active_power": 0,
                "grid_power": 0,
                "battery_charge_power": 0,
                "battery_discharge_power": 0,
            },
            alerts={},
            stale=False,
        )

    def test_today_totals_start_at_configured_local_midnight(self) -> None:
        _, day_start_utc, _, _ = self.poller._local_day_bounds()
        self._store_power_sample(day_start_utc - timedelta(minutes=10), 1000)
        self._store_power_sample(day_start_utc, 1000)
        self._store_power_sample(day_start_utc + timedelta(hours=1), 1000)

        totals = self.poller.get_today_totals()

        self.assertEqual(totals["period"], "today")
        self.assertEqual(totals["timezone"], "Europe/Sofia")
        self.assertEqual(totals["energy_kwh"]["pv_produced"], 1.0)


if __name__ == "__main__":
    unittest.main()
