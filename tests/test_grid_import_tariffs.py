import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock
from zoneinfo import ZoneInfo

from axpert_platform.backend.db import Database
from axpert_platform.backend.poller import PollingService
from axpert_platform.backend.tariffs import (
    load_grid_import_tariff_revisions,
    normalize_grid_import_tariff_config,
    save_grid_import_tariff_config,
)


class GridImportTariffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp_dir.name) / "axpert.db")
        self.db.initialize()
        self.db.set_setting("automation_night_tariff", {"timezone": "UTC"})
        self.db.set_setting(
            "grid_import_tariffs",
            {
                "enabled": True,
                "provider": "electrohold",
                "currency": "BGN",
                "timezone": "Europe/Sofia",
                "periods": [
                    {"id": "day", "label": "Day", "start": "07:00", "end": "22:00", "price_per_kwh": 0.30},
                    {"id": "night", "label": "Night", "start": "22:00", "end": "07:00", "price_per_kwh": 0.15},
                ],
            },
        )
        self.poller = PollingService(
            client=Mock(),
            db=self.db,
            mqtt=Mock(),
            metrics=Mock(),
            scan_interval=2,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _store_grid_sample(self, local_dt: datetime, watts: float = 1000, load_watts: float = 0) -> None:
        self.db.store_sample(
            collected_at=local_dt.astimezone(ZoneInfo("UTC")).isoformat(),
            metrics={
                "pv_total_power": 0,
                "pv_power": 0,
                "pv2_power": 0,
                "ac_output_active_power": load_watts,
                "grid_power": watts,
                "battery_charge_power": 0,
                "battery_discharge_power": 0,
                "battery_capacity": 50,
                "battery_voltage": 52,
                "heat_sink_temperature": 35,
            },
            alerts={},
            stale=False,
        )

    def _current_pricing_date(self):
        _, day_start_utc, _, _ = self.poller._local_day_bounds()
        return day_start_utc.astimezone(ZoneInfo("Europe/Sofia")).date()

    def test_cost_is_split_when_interval_crosses_tariff_boundary(self) -> None:
        tz = ZoneInfo("Europe/Sofia")
        pricing_date = self._current_pricing_date()
        self._store_grid_sample(datetime(pricing_date.year, pricing_date.month, pricing_date.day, 21, 0, tzinfo=tz))
        self._store_grid_sample(datetime(pricing_date.year, pricing_date.month, pricing_date.day, 23, 0, tzinfo=tz))

        history = self.db.get_recent_samples(datetime(2000, 1, 1, 0, 0, tzinfo=ZoneInfo("UTC")))
        cost = self.poller._grid_import_cost(history)

        self.assertEqual(cost["timezone"], "Europe/Sofia")
        self.assertEqual(cost["total_grid_import_kwh"], 2.0)
        self.assertEqual(cost["priced_grid_import_kwh"], 2.0)
        self.assertEqual(cost["total_cost"], 0.45)
        by_id = {item["id"]: item for item in cost["tariffs"]}
        self.assertEqual(by_id["day"]["kwh"], 1.0)
        self.assertEqual(by_id["day"]["cost"], 0.3)
        self.assertEqual(by_id["night"]["kwh"], 1.0)
        self.assertEqual(by_id["night"]["cost"], 0.15)

    def test_savings_use_locally_supplied_load_at_the_active_tariff_price(self) -> None:
        tz = ZoneInfo("Europe/Sofia")
        pricing_date = self._current_pricing_date()
        self._store_grid_sample(
            datetime(pricing_date.year, pricing_date.month, pricing_date.day, 21, 0, tzinfo=tz),
            watts=1000,
            load_watts=2000,
        )
        self._store_grid_sample(
            datetime(pricing_date.year, pricing_date.month, pricing_date.day, 23, 0, tzinfo=tz),
            watts=1000,
            load_watts=2000,
        )

        history = self.db.get_recent_samples(datetime(2000, 1, 1, 0, 0, tzinfo=ZoneInfo("UTC")))
        cost = self.poller._grid_import_cost(history)

        self.assertEqual(cost["total_locally_supplied_kwh"], 2.0)
        self.assertEqual(cost["priced_locally_supplied_kwh"], 2.0)
        self.assertEqual(cost["estimated_savings"], 0.45)
        self.assertEqual(cost["estimated_cost_without_local_supply"], 0.9)

    def test_price_change_only_applies_from_its_effective_timestamp(self) -> None:
        tz = ZoneInfo("Europe/Sofia")
        pricing_date = self._current_pricing_date()
        old_config = normalize_grid_import_tariff_config({
            "enabled": True,
            "provider": "electrohold",
            "currency": "BGN",
            "timezone": "Europe/Sofia",
            "periods": [{"id": "all_day", "label": "All day", "start": "00:00", "end": "00:00", "price_per_kwh": 0.20}],
        })
        new_config = normalize_grid_import_tariff_config({
            **old_config,
            "periods": [{"id": "all_day", "label": "All day", "start": "00:00", "end": "00:00", "price_per_kwh": 0.40}],
        })
        self.db.set_setting("grid_import_tariffs", old_config)
        changed_at = datetime(pricing_date.year, pricing_date.month, pricing_date.day, 12, 0, tzinfo=tz)
        saved = save_grid_import_tariff_config(self.db, new_config, effective_from=changed_at)

        for hour in (10, 12, 14):
            self._store_grid_sample(
                datetime(pricing_date.year, pricing_date.month, pricing_date.day, hour, 0, tzinfo=tz),
                watts=1000,
                load_watts=2000,
            )
        history = self.db.get_recent_samples(datetime(2000, 1, 1, 0, 0, tzinfo=ZoneInfo("UTC")))
        cost = self.poller._grid_import_cost(history)

        self.assertEqual(saved["revision_count"], 2)
        self.assertEqual(len(load_grid_import_tariff_revisions(self.db)), 2)
        self.assertEqual(cost["total_grid_import_kwh"], 4.0)
        self.assertEqual(cost["total_cost"], 1.2)
        self.assertEqual(cost["estimated_savings"], 1.2)
        tariff = cost["tariffs"][0]
        self.assertEqual(tariff["min_price_per_kwh"], 0.2)
        self.assertEqual(tariff["max_price_per_kwh"], 0.4)

    def test_statistics_view_includes_cost_summary(self) -> None:
        tz = ZoneInfo("Europe/Sofia")
        pricing_date = self._current_pricing_date()
        self._store_grid_sample(datetime(pricing_date.year, pricing_date.month, pricing_date.day, 21, 0, tzinfo=tz))
        self._store_grid_sample(datetime(pricing_date.year, pricing_date.month, pricing_date.day, 23, 0, tzinfo=tz))

        self.poller._update_daily_aggregate()
        stats_view = self.poller.get_statistics_view(period="daily", points=1)

        self.assertEqual(stats_view["costs"]["currency"], "BGN")
        self.assertEqual(stats_view["costs"]["total_cost"], 0.45)
        self.assertEqual(stats_view["buckets"][-1]["stats"]["grid_import_cost"], 0.45)
        self.assertIn("estimated_savings", stats_view["costs"])
        self.assertIn("estimated_savings", stats_view["buckets"][-1]["stats"])

    def test_prospective_save_only_needs_current_daily_aggregate_rebuild(self) -> None:
        tz = ZoneInfo("Europe/Sofia")
        pricing_date = self._current_pricing_date()
        self._store_grid_sample(datetime(pricing_date.year, pricing_date.month, pricing_date.day, 10, 0, tzinfo=tz))
        self._store_grid_sample(datetime(pricing_date.year, pricing_date.month, pricing_date.day, 11, 0, tzinfo=tz))

        rebuilt = self.poller.rebuild_current_daily_aggregate()

        self.assertEqual(rebuilt, 1)
        self.assertEqual(len(self.db.get_daily_aggregates()), 1)

    def test_overlapping_tariffs_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            normalize_grid_import_tariff_config(
                {
                    "periods": [
                        {"label": "A", "start": "07:00", "end": "12:00", "price_per_kwh": 0.1},
                        {"label": "B", "start": "11:00", "end": "15:00", "price_per_kwh": 0.2},
                    ]
                }
            )


if __name__ == "__main__":
    unittest.main()
