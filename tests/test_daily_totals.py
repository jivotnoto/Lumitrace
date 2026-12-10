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

    def _store_power_sample(self, collected_at, watts: float, pv1_watts: float | None = None, pv2_watts: float = 0) -> None:
        self.db.store_sample(
            collected_at=collected_at.isoformat(),
            metrics={
                "pv_total_power": watts,
                "pv_power": watts if pv1_watts is None else pv1_watts,
                "pv2_power": pv2_watts,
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

    def test_statistics_view_keeps_total_and_tracker_split_averages(self) -> None:
        _, day_start_utc, _, _ = self.poller._local_day_bounds()
        self._store_power_sample(day_start_utc, 1500, pv1_watts=1000, pv2_watts=500)
        self._store_power_sample(day_start_utc + timedelta(hours=1), 2100, pv1_watts=1200, pv2_watts=900)

        self.poller._update_daily_aggregate()
        stats_view = self.poller.get_statistics_view(period="daily", points=1)

        self.assertEqual(stats_view["metrics"]["pv_total_power_avg"]["avg"], 1800.0)
        self.assertEqual(stats_view["metrics"]["pv_power_avg"]["avg"], 1100.0)
        self.assertEqual(stats_view["metrics"]["pv2_power_avg"]["avg"], 700.0)
        self.assertEqual(stats_view["buckets"][-1]["stats"]["pv_total_power_avg"], 1800.0)
        self.assertEqual(stats_view["buckets"][-1]["stats"]["pv_power_avg"], 1100.0)
        self.assertEqual(stats_view["buckets"][-1]["stats"]["pv2_power_avg"], 700.0)

    def test_statistics_view_backfills_missing_tracker_aggregate_fields(self) -> None:
        bucket, day_start_utc, _, _ = self.poller._local_day_bounds()
        self._store_power_sample(day_start_utc, 1500, pv1_watts=1000, pv2_watts=500)
        self._store_power_sample(day_start_utc + timedelta(hours=1), 2100, pv1_watts=1200, pv2_watts=900)
        self.db.upsert_daily_aggregate(
            bucket,
            {
                "pv_power_avg": 1100.0,
                "load_power_avg": 0.0,
                "grid_power_avg": 0.0,
                "battery_capacity_avg": 0.0,
                "battery_voltage_avg": 0.0,
                "heat_sink_temperature_avg": 0.0,
                "sample_count": 2,
                "pv_produced_kwh": 1.8,
                "load_consumed_kwh": 0.0,
                "grid_imported_kwh": 0.0,
                "battery_charge_kwh": 0.0,
                "battery_discharge_kwh": 0.0,
            },
        )

        stats_view = self.poller.get_statistics_view(period="daily", points=1)
        stored_row = self.db.get_daily_aggregates()[-1]

        self.assertEqual(stats_view["buckets"][-1]["stats"]["pv_total_power_avg"], 1800.0)
        self.assertEqual(stats_view["buckets"][-1]["stats"]["pv2_power_avg"], 700.0)
        self.assertEqual(stored_row["stats"]["pv_total_power_avg"], 1800.0)
        self.assertEqual(stored_row["stats"]["pv2_power_avg"], 700.0)


if __name__ == "__main__":
    unittest.main()
